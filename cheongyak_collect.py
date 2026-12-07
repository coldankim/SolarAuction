"""
청약 정보 수집 (PC, 표준 라이브러리만) → cy_data.json (서버의 cheongyak.php 화면이 검색)

  python cheongyak_collect.py           수집 (마지막 수집 뒤 3시간이 안 지났으면 건너뜀)
  python cheongyak_collect.py --force   바로 수집
  python cheongyak_collect.py --check   API별로 한 건씩만 불러 응답이 오는지 확인 (파일은 안 씀)

pc_run.py가 알림 수집 뒤에 부르고, 결과 cy_data.json을 서버 앱 폴더로 올린다.

쓰는 공공데이터포털 API (API_key.env의 ONBID_SERVICE_KEY 하나로 됨, 서비스마다 '활용신청'은 따로 해야 함)
  - 한국부동산원_청약홈 분양정보 조회 서비스 (data.go.kr 15098547)
      api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/get{APT,UrbtyOfctl,Remndr,PblPvtRent,OPT}LttotPblancDetail / ...Mdl
  - 한국부동산원_청약홈 청약접수 경쟁률 및 특별공급 신청현황 조회 서비스 (data.go.kr 15098905)
      api.odcloud.kr/api/ApplyhomeInfoCmpetRtSvc/v1/get...Cmpet, getAptLttotPblancScore
  - 한국토지주택공사_분양임대공고문 조회 서비스 (data.go.kr 15058530)
      apis.data.go.kr/B552555/lhLeaseNoticeInfo1/lhLeaseNoticeInfo1

캐시 cy_cache.json (PC에만): 주택형·경쟁률·당첨가점은 한 번 받으면 바뀌지 않으므로 다시 부르지 않는다.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

OUT = os.path.join(BASE, "cy_data.json")
CACHE = os.path.join(BASE, "cy_cache.json")
DAYS_BACK = 365          # 공고일 기준 최근 1년치
MIN_GAP_HOURS = 3        # 2시간마다 불려도 3시간 간격으로만 수집
MAX_DETAIL_CALLS = 400   # 한 번 실행에서 주택형·경쟁률 조회 최대 호출 수 (개발계정 하루 한도 넉넉히 아래)
CMPET_GIVE_UP_DAYS = 60  # 발표 뒤 이만큼 지나도 경쟁률이 비어 있으면 더 묻지 않음

AH = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/"
CR = "https://api.odcloud.kr/api/ApplyhomeInfoCmpetRtSvc/v1/"
LH = "https://apis.data.go.kr/B552555/lhLeaseNoticeInfo1/lhLeaseNoticeInfo1"

# 청약홈 공고 종류: (코드, 화면 이름, 목록 API, 주택형 API, 경쟁률 API)
AH_KINDS = [
    ("apt", "APT", "getAPTLttotPblancDetail", "getAPTLttotPblancMdl", "getAPTLttotPblancCmpet"),
    ("ofc", "오피스텔·도시형·민간임대", "getUrbtyOfctlLttotPblancDetail", "getUrbtyOfctlLttotPblancMdl",
     "getUrbtyOfctlLttotPblancCmpet"),
    ("rem", "무순위·잔여세대", "getRemndrLttotPblancDetail", "getRemndrLttotPblancMdl", "getRemndrLttotPblancCmpet"),
    ("pvr", "공공지원민간임대", "getPblPvtRentLttotPblancDetail", "getPblPvtRentLttotPblancMdl",
     "getPblPvtRentLttotPblancCmpet"),
    ("opt", "임의공급", "getOPTLttotPblancDetail", "getOPTLttotPblancMdl", "getOPTLttotPblancCmpet"),
]
# LH 공고 유형 (UPP_AIS_TP_CD): 주택 관련만
LH_TYPES = [("05", "LH 분양주택"), ("06", "LH 임대주택"), ("39", "LH 신혼희망타운"), ("13", "LH 주거복지")]

SIDO = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남",
        "경북", "경남", "제주"]
SIDO_FULL = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
    "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
    "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북",
    "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주", "제주도": "제주",
}


def log(msg):
    print(f"[청약] {msg}", flush=True)


def read_env(path):
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip()
    return env


def service_key():
    env = read_env(os.path.join(BASE, "API_key.env"))
    key = env.get("DATA_GO_KR_KEY") or env.get("ONBID_SERVICE_KEY")  # 공공데이터포털 키는 계정당 하나
    if not key:
        raise SystemExit("API_key.env에 ONBID_SERVICE_KEY(공공데이터포털 키)가 없습니다")
    return key if "%" in key else urllib.parse.quote(key, safe="")  # Encoding 키는 그대로, Decoding 키는 인코딩


def get_json(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=60) as r:
                text = r.read().decode("utf-8", "replace")
            try:
                return json.loads(text)
            except ValueError:
                # 공공데이터포털은 키 오류 등을 XML로 돌려줌
                raise RuntimeError("JSON 아님: " + " ".join(text.split())[:200])
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:200]
            last = RuntimeError(f"HTTP {e.code} {' '.join(body.split())}")
            if e.code in (401, 403):  # 활용신청 안 됨 / 키 오류는 다시 해도 같음
                break
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(2 + i * 3)
    raise last


class Collector:
    def __init__(self, key):
        self.key = key
        self.calls = 0
        self.errors = []

    def odcloud(self, base, op, params):
        q = "&".join(f"{urllib.parse.quote(k, safe='[]:')}={urllib.parse.quote(str(v))}" for k, v in params.items())
        self.calls += 1
        time.sleep(0.15)
        return get_json(f"{base}{op}?serviceKey={self.key}&{q}")

    def odcloud_all(self, base, op, cond, per=500, limit_pages=40):
        rows, page = [], 1
        while page <= limit_pages:
            d = self.odcloud(base, op, dict(cond, page=page, perPage=per))
            data = d.get("data") or []
            rows += data
            total = d.get("matchCount") or d.get("totalCount") or 0
            if not data or page * per >= total:
                break
            page += 1
        return rows

    def err(self, what, e):
        msg = f"{what}: {type(e).__name__}: {e}"
        log("오류 " + msg)
        self.errors.append(msg[:300])


# ---------------------------------------------------------------- 정리 도우미

def pick(row, *keys):
    for k in keys:
        v = row.get(k)
        if v not in (None, "", " "):
            return str(v).strip()
    return ""


def ymd(v):
    """'2026-12-07', '20261207', '2026.12.07', '2026-12-07 10:00' → '2026-12-07' (없으면 '')"""
    s = "".join(ch for ch in str(v or "") if ch.isdigit())
    if len(s) >= 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    if len(s) == 6:  # 입주예정월 YYYYMM
        return f"{s[:4]}-{s[4:6]}"
    return ""


def to_int(v):
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


def sido_of(*texts):
    for t in texts:
        t = (t or "").strip()
        if not t:
            continue
        first = t.split()[0]
        if first in SIDO_FULL:
            return SIDO_FULL[first]
        for s in SIDO:
            if first.startswith(s):
                return s
    return ""


def first_date(row, *keys):
    for k in keys:
        d = ymd(row.get(k))
        if d:
            return d
    return ""


def ah_item(kind, kname, r):
    mng, pb = pick(r, "HOUSE_MANAGE_NO"), pick(r, "PBLANC_NO")
    addr = pick(r, "HSSPLY_ADRES", "HSSPLY_ADRES1")
    area = pick(r, "SUBSCRPT_AREA_CODE_NM")
    # 접수 시작·끝: APT는 특별공급 시작 ~ 1·2순위 끝, 그 밖은 청약접수 시작·끝
    start = first_date(r, "SPSPLY_RCEPT_BGNDE", "RCEPT_BGNDE", "SUBSCRPT_RCEPT_BGNDE", "GNRL_RCPTDE",
                       "GNRL_RNK1_CRSPAREA_RCPTDE", "NSPRC_RCEPT_BGNDE")
    end = first_date(r, "RCEPT_ENDDE", "SUBSCRPT_RCEPT_ENDDE", "GNRL_RNK2_ETC_AREA_ENDDE", "GNRL_RNK2_ETC_GG_ENDDE",
                     "GNRL_RNK2_CRSPAREA_ENDDE", "GNRL_RNK1_ETC_AREA_ENDDE", "GNRL_RNK1_CRSPAREA_ENDDE",
                     "GNRL_ENDDE", "NSPRC_RCEPT_ENDDE") or start
    sub = " ".join(x for x in (pick(r, "HOUSE_DTL_SECD_NM", "HOUSE_SECD_NM", "SEARCH_HOUSE_SECD_NM"),
                               pick(r, "RENT_SECD_NM")) if x)
    return {
        "id": f"ah-{kind}-{mng}-{pb}", "src": "청약홈", "kind": kind, "kname": kname, "sub": sub,
        "mng": mng, "pb": pb,
        "name": pick(r, "HOUSE_NM"), "sido": sido_of(area, addr) or area, "area": area, "addr": addr,
        "units": to_int(pick(r, "TOT_SUPLY_HSHLDCO", "SUPLY_HSHLDCO")),
        "notice": first_date(r, "RCRIT_PBLANC_DE", "PBLANC_DE"),
        "start": start, "end": end,
        "spStart": first_date(r, "SPSPLY_RCEPT_BGNDE"), "spEnd": first_date(r, "SPSPLY_RCEPT_ENDDE"),
        "r1": first_date(r, "GNRL_RNK1_CRSPAREA_RCPTDE"), "r2": first_date(r, "GNRL_RNK2_CRSPAREA_RCPTDE"),
        "win": first_date(r, "PRZWNER_PRESNATN_DE"),
        "cStart": first_date(r, "CNTRCT_CNCLS_BGNDE"), "cEnd": first_date(r, "CNTRCT_CNCLS_ENDDE"),
        "moveIn": ymd(pick(r, "MVN_PREARNGE_YM")),
        "builder": pick(r, "CNSTRCT_ENTRPS_NM", "BSNS_MBY_NM"), "tel": pick(r, "MDHS_TELNO"),
        "speculative": pick(r, "SPECLT_RDN_EARTH_AT") == "Y", "ceiling": pick(r, "PARCPRC_ULS_AT") == "Y",
        "url": pick(r, "PBLANC_URL"), "home": pick(r, "HMPG_ADRES"),
    }


def model_row(r):
    return {"ty": pick(r, "HOUSE_TY", "TP"), "ar": pick(r, "SUPLY_AR", "EXCLUSE_AR"),
            "n": to_int(pick(r, "SUPLY_HSHLDCO")), "sp": to_int(pick(r, "SPSPLY_HSHLDCO")),
            "price": to_int(pick(r, "LTTOT_TOP_AMOUNT", "SUPLY_AMOUNT"))}  # 만원


def cmpet_row(r):
    return {"ty": pick(r, "HOUSE_TY"), "n": to_int(pick(r, "SUPLY_HSHLDCO")),
            "rank": pick(r, "SUBSCRPT_RANK_CODE"), "reside": pick(r, "RESIDE_SENM", "RESIDNT_PRIOR_SENM", "SPSPLY_KND_NM"),
            "req": to_int(pick(r, "REQ_CNT")), "rate": pick(r, "CMPET_RATE")}


def score_row(r):
    return {"ty": pick(r, "HOUSE_TY"), "reside": pick(r, "RESIDE_SENM"),
            "low": pick(r, "LWET_SCORE"), "top": pick(r, "TOP_SCORE"), "avg": pick(r, "AVRG_SCORE")}


# ---------------------------------------------------------------- LH

def lh_rows(data):
    """LH 응답: [{dsSch:[..]}, {dsList:[..], resHeader:[..]}] 또는 일반 data.go.kr 형태."""
    if isinstance(data, list):
        for part in data:
            if isinstance(part, dict):
                for k in ("dsList", "DS_LIST"):
                    if isinstance(part.get(k), list):
                        return part[k]
        return []
    if isinstance(data, dict):
        body = (data.get("response") or {}).get("body") or {}
        items = body.get("items") or {}
        it = items.get("item") if isinstance(items, dict) else items
        return it if isinstance(it, list) else ([it] if it else [])
    return []


def lh_item(tname, r):
    pid = pick(r, "PAN_ID")
    region = pick(r, "CNP_CD_NM")
    return {
        "id": f"lh-{pid or pick(r, 'PAN_NM')}", "src": "LH", "kind": "lh", "kname": tname,
        "sub": pick(r, "AIS_TP_CD_NM"), "name": pick(r, "PAN_NM"),
        "sido": sido_of(region) or region, "area": region, "addr": "",
        "units": None, "notice": first_date(r, "PAN_NT_ST_DT", "PAN_DT"),
        "start": "", "end": first_date(r, "CLSG_DT"), "win": "",
        "lhStatus": pick(r, "PAN_SS"), "url": pick(r, "DTL_URL", "DTL_URL_MOB"),
    }


def collect_lh(c, since, until):
    items = []
    for code, tname in LH_TYPES:
        page = 1
        while page <= 10:
            rows = None
            for fmt in ("%Y.%m.%d", "%Y-%m-%d"):  # 명세는 점(.) 형식, 일부 예시는 하이픈
                params = {"PG_SZ": 1000, "PAGE": page, "UPP_AIS_TP_CD": code,
                          "PAN_NT_ST_DT": since.strftime(fmt), "CLSG_DT": until.strftime(fmt)}
                url = f"{LH}?serviceKey={c.key}&{urllib.parse.urlencode(params)}"
                c.calls += 1
                time.sleep(0.3)
                try:
                    rows = lh_rows(get_json(url))
                    break
                except Exception as e:  # noqa: BLE001
                    if fmt == "%Y-%m-%d":
                        c.err(f"LH {tname}", e)
            if not rows:
                break
            items += [lh_item(tname, r) for r in rows if pick(r, "PAN_ID", "PAN_NM")]
            total = to_int(pick(rows[0], "ALL_CNT")) or 0
            if page * 1000 >= total:
                break
            page += 1
    seen, out = set(), []
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    return out


# ---------------------------------------------------------------- 실행

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    try:
        import kepco  # 다른 프로그램이 파일을 잡고 있으면 재시도
        kepco.safe_replace(tmp, path)
    except ImportError:
        os.replace(tmp, path)


def check():
    """API별로 한 건씩만 불러 본다 (활용신청이 됐는지 확인용)."""
    c = Collector(service_key())
    today = dt.date.today()
    since = today - dt.timedelta(days=60)
    for kind, kname, op, _, _ in AH_KINDS:
        try:
            d = c.odcloud(AH, op, {"page": 1, "perPage": 1, "cond[RCRIT_PBLANC_DE::GTE]": since.isoformat()})
            log(f"청약홈 {kname}: OK (최근 60일 {d.get('matchCount')}건)")
        except Exception as e:  # noqa: BLE001
            log(f"청약홈 {kname}: 실패 {e}")
    try:
        d = c.odcloud(CR, "getAPTLttotPblancCmpet", {"page": 1, "perPage": 1})
        log(f"청약홈 경쟁률: OK (전체 {d.get('totalCount')}건)")
    except Exception as e:  # noqa: BLE001
        log(f"청약홈 경쟁률: 실패 {e}")
    lh = collect_lh(c, since, today + dt.timedelta(days=90))
    log(f"LH 공고: {len(lh)}건" + (f" (오류 {c.errors[-1]})" if c.errors else ""))


def main():
    args = sys.argv[1:]
    if "--check" in args:
        return check()
    old = load_json(OUT, {})
    if "--force" not in args and old.get("updated"):
        try:
            age = time.time() - dt.datetime.fromisoformat(old["updated"]).timestamp()
            if age < MIN_GAP_HOURS * 3600:
                return log(f"마지막 수집 {int(age / 60)}분 전이라 건너뜀")
        except ValueError:
            pass

    c = Collector(service_key())
    cache = load_json(CACHE, {})  # id → {"models": [...], "cmpet": [...], "score": [...], "cTry": "YYYY-MM-DD"}
    today = dt.date.today()
    since = today - dt.timedelta(days=DAYS_BACK)
    items = []
    old_by_kind = {}
    for it in old.get("items", []):
        old_by_kind.setdefault(it.get("kind"), []).append(it)

    for kind, kname, op, _, _ in AH_KINDS:
        try:
            rows = c.odcloud_all(AH, op, {"cond[RCRIT_PBLANC_DE::GTE]": since.isoformat()})
            got = [ah_item(kind, kname, r) for r in rows]
            log(f"청약홈 {kname}: {len(got)}건")
            items += got
        except Exception as e:  # noqa: BLE001  실패하면 지난번 값을 그대로 둔다
            c.err(f"청약홈 {kname}", e)
            items += old_by_kind.get(kind, [])

    try:
        lh = collect_lh(c, since, today + dt.timedelta(days=365))
        log(f"LH 공고: {len(lh)}건")
        items += lh if lh or not c.errors else old_by_kind.get("lh", [])
    except Exception as e:  # noqa: BLE001
        c.err("LH", e)
        items += old_by_kind.get("lh", [])

    # 주택형(분양가)·경쟁률·당첨가점: 새 공고만, 최신 공고부터, 호출 수 한도 안에서
    kinds = {k[0]: k for k in AH_KINDS}
    budget = MAX_DETAIL_CALLS
    todo = sorted((it for it in items if it["src"] == "청약홈"), key=lambda x: x.get("notice") or "", reverse=True)
    for it in todo:
        if budget <= 0:
            break
        ent = cache.setdefault(it["id"], {})
        cond = {"cond[HOUSE_MANAGE_NO::EQ]": it["mng"], "cond[PBLANC_NO::EQ]": it["pb"]}
        _, _, _, mdl_op, cmp_op = kinds[it["kind"]]
        if "models" not in ent:
            try:
                ent["models"] = [model_row(r) for r in c.odcloud_all(AH, mdl_op, cond, per=200, limit_pages=2)]
            except Exception as e:  # noqa: BLE001
                c.err(f"주택형 {it['name']}", e)
            budget -= 1
        done_day = it.get("win") or it.get("end")
        if "cmpet" not in ent and done_day and done_day < today.isoformat() and ent.get("cTry") != today.isoformat():
            try:
                rows = c.odcloud_all(CR, cmp_op, cond, per=200, limit_pages=3)
                if it["kind"] == "apt":
                    srows = c.odcloud_all(CR, "getAptLttotPblancScore", cond, per=200, limit_pages=3)
                    budget -= 1
                else:
                    srows = []
                give_up = (today - dt.date.fromisoformat(done_day)).days > CMPET_GIVE_UP_DAYS
                if rows or give_up:
                    ent["cmpet"] = [cmpet_row(r) for r in rows]
                    ent["score"] = [score_row(r) for r in srows]
                else:
                    ent["cTry"] = today.isoformat()  # 아직 안 나옴 → 내일 다시
            except Exception as e:  # noqa: BLE001
                c.err(f"경쟁률 {it['name']}", e)
                ent["cTry"] = today.isoformat()
            budget -= 1

    keep = set()
    for it in items:
        ent = cache.get(it["id"])
        if ent:
            keep.add(it["id"])
            for k in ("models", "cmpet", "score"):
                if ent.get(k):
                    it[k] = ent[k]
    cache = {k: v for k, v in cache.items() if k in keep}  # 기간이 지나 목록에서 빠진 공고는 캐시에서도 지움

    out = {"updated": dt.datetime.now().isoformat(timespec="seconds"), "since": since.isoformat(),
           "calls": c.calls, "errors": c.errors[:20], "items": items}
    save_json(CACHE, cache)
    save_json(OUT, out)
    log(f"저장 {len(items)}건, API 호출 {c.calls}회" + (f", 오류 {len(c.errors)}건" if c.errors else ""))


if __name__ == "__main__":
    main()
