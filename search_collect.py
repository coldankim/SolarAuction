"""
물건 검색 페이지(search.php)용 데이터 수집 — 태양광과 상관없이 전국(또는 지정 시도)의 경매·공매 부동산 물건 전체

  python search_collect.py           오래된 지역부터 시간 예산(SEARCH_BUDGET_MIN) 안에서 새로 조회 → search_out/ 파일 만들기
  python search_collect.py --build   조회 없이 search_out/ 파일만 다시 만들기
  python search_collect.py --status  지역별 마지막 조회 시각·건수 보기 (--status 과천 처럼 이름으로 거르기)

pc_run.py 가 알림 수집 뒤에 부르고, search_out/ 에서 바뀐 파일만 서버 앱 폴더로 올린다.

사이트·한도 부담을 줄이는 방식
  - 지역(온비드는 시도, 법원경매는 시군구) 단위로 나눠 SEARCH_REFRESH_HOURS(기본 24시간)마다 한 번씩만 새로 조회
  - 한 번 실행에 SEARCH_BUDGET_MIN(기본 10분)까지만 조회하고, 남은 지역은 다음 실행(2시간 뒤)에 이어서
  - 온비드(공공데이터포털)는 하루 SEARCH_ONBID_MAX_CALLS(기본 400)회까지만 (알림 수집 몫은 따로 남김)
  - 법원경매는 courtauction.py 그대로 요청 간 2초
조회에 실패한 지역은 예전 결과를 그대로 둔다.

결과 파일 (search_out/)
  srch_meta.json     갱신 시각, 시도별 건수·시군구 목록·용도 목록
  srch_<시도코드>.json 그 시도의 물건 목록 (검색 화면이 고른 시도만 받아서 브라우저에서 거른다)
외부 패키지 없이 파이썬 기본 라이브러리만 사용한다.
"""
import hashlib
import json
import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import courtauction
import onbid_alert as oa
from kepco import safe_replace

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "search_state.json")
OUT_DIR = os.path.join(BASE, "search_out")
KST = timezone(timedelta(hours=9))
COURT_VER = 2  # 2: 매각기일 범위를 60일로 넓힘 (그 전에 받은 법원경매 지역은 다시 조회)

# 시도 코드(법정동 앞 2자리)와 표시 이름. 이름은 옛 이름(강원도·전라북도)과 줄임말도 같은 코드로 맞춘다
SIDO = [("11", "서울특별시"), ("26", "부산광역시"), ("27", "대구광역시"), ("28", "인천광역시"), ("29", "광주광역시"),
        ("30", "대전광역시"), ("31", "울산광역시"), ("36", "세종특별자치시"), ("41", "경기도"), ("51", "강원특별자치도"),
        ("43", "충청북도"), ("44", "충청남도"), ("52", "전북특별자치도"), ("46", "전라남도"), ("47", "경상북도"),
        ("48", "경상남도"), ("50", "제주특별자치도")]
SIDO_NAME = dict(SIDO)
_PREFIX = [("서울", "11"), ("부산", "26"), ("대구", "27"), ("인천", "28"), ("광주", "29"), ("대전", "30"), ("울산", "31"),
           ("세종", "36"), ("경기", "41"), ("강원", "51"), ("충청북", "43"), ("충북", "43"), ("충청남", "44"), ("충남", "44"),
           ("전라북", "52"), ("전북", "52"), ("전라남", "46"), ("전남", "46"), ("경상북", "47"), ("경북", "47"),
           ("경상남", "48"), ("경남", "48"), ("제주", "50")]
# 온비드 조회에 쓸 시도 이름 (새 이름으로 없으면 옛 이름으로 한 번 더)
ONBID_ALT = {"51": ["강원특별자치도", "강원도"], "52": ["전북특별자치도", "전라북도"]}

# 용도 중분류 → 화면의 큰 분류
GROUP = {"토지": "토지", "주거용건물": "주거", "상가용및업무용건물": "상가·업무", "산업용및기타특수용건물": "공장·산업"}


def sido_code(name):
    name = (name or "").strip()
    for p, c in _PREFIX:
        if name.startswith(p):
            return c
    return None


def today():
    return datetime.now(KST).strftime("%Y%m%d")


def log(msg):
    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M:%S}] [검색수집] {msg}", flush=True)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    safe_replace(tmp, path)


def parse_scope(s):
    """SEARCH_REGIONS: 비우면 전국, '경기도;충청남도'처럼 시도 목록이면 그 시도만 → 시도코드 목록."""
    codes = []
    for part in (s or "").replace("\n", ";").replace(",", ";").split(";"):
        c = sido_code(part.split(":")[0])
        if c and c not in codes:
            codes.append(c)
    return codes or [c for c, _ in SIDO]


# ---------------------------------------------------------------- 물건 → 검색용 한 줄

def num(v):
    try:
        n = float(str(v).replace(",", ""))
        return int(n) if n == int(n) else n
    except (TypeError, ValueError):
        return None


def to_row(it):
    court = it.get("source") == "court"
    mcls = it.get("cltrUsgMclsCtgrNm") or ""
    usage = (it.get("cltrUsgSclsCtgrNm") or "").strip()
    return {
        "id": str(it.get("onbidCltrno")),
        "src": "c" if court else "o",
        "sd": it.get("lctnSdnm") or "",
        "sgg": (it.get("lctnSggnm") or "").strip(),
        "emd": (it.get("lctnEmdNm") or "").strip(),
        "nm": (it.get("onbidCltrNm") or "").strip(),
        "grp": GROUP.get(mcls, "기타"),
        "use": usage or mcls,
        "low": num(it.get("lowstBidPrcIndctCont")),
        "apsl": num(it.get("apslEvlAmt")),
        "bgn": it.get("cltrBidBgngDt") or "",
        "end": it.get("cltrBidEndDt") or "",
        "usbd": int(it.get("usbdNft") or 0),
        "st": it.get("pbctStatNm") or "",
        "org": (it.get("orgNm") or "").strip(),
        "land": num(it.get("landSqms")),
        "bld": num(it.get("bldSqms")),
        "area": it.get("areaText") or "",
        "share": 1 if it.get("alcYn") == "Y" else 0,
        "mng": it.get("cltrMngNo") or "",
        "prpt": it.get("prptDivNm") or "",
        "link": oa.detail_link(it) or "",
        "note": (it.get("note") or "").strip()[:100],
        "img": it.get("thnlImgUrlAdr") or "",
    }


# ---------------------------------------------------------------- 수집

class Budget:
    def __init__(self, minutes):
        self.end = time.time() + minutes * 60

    def left(self):
        return self.end - time.time()


def onbid_unit(env, state, sd, max_calls):
    """온비드 한 시도 전체(모든 페이지, 회차 포함) → {물건번호: 행}. 한도에 닿으면 None."""
    key = env["ONBID_SERVICE_KEY"]
    key_q = key if "%" in key else urllib.parse.quote(key, safe="")
    calls = state.setdefault("onbid_calls", {})
    if calls.get("day") != today():
        calls.update(day=today(), n=0)
    pvct_list = [x.strip() for x in (env.get("PVCT_TRGT_YN") or "N,Y").split(",") if x.strip()]
    found = {}
    for name in ONBID_ALT.get(sd, [SIDO_NAME[sd]]):
        rows = []
        for pvct in pvct_list:
            page = 1
            while True:
                if calls["n"] >= max_calls:
                    log(f"온비드 오늘 호출 한도({max_calls}회)에 닿아 멈춤 → 내일 이어서")
                    return None
                params = {"pageNo": page, "numOfRows": 100, "resultType": "json",
                          "prptDivCd": env.get("PRPT_DIV_CD") or oa.ALL_PRPT, "pvctTrgtYn": pvct, "lctnSdnm": name}
                if env.get("DSPS_MTHOD_CD"):
                    params["dspsMthodCd"] = env["DSPS_MTHOD_CD"]
                calls["n"] += 1
                status, text = oa.http(f"{oa.ONBID_URL}?serviceKey={key_q}&{urllib.parse.urlencode(params)}", timeout=60)
                try:
                    data = json.loads(text)
                except ValueError:
                    raise oa.AlertError(f"온비드 응답 해석 실패 ({status}): {text[:200]}")
                header = data.get("header") or data.get("result") or {}
                if header.get("resultCode") == "03":
                    break
                if header.get("resultCode") != "00":
                    raise oa.AlertError(f"온비드 오류 ({status}): {text[:200]}")
                body = data.get("body") or {}
                got = (body.get("items") or {}).get("item") or []
                if isinstance(got, dict):
                    got = [got]
                rows.extend(got)
                if page * 100 >= int(body.get("totalCount") or 0) or not got:
                    break
                page += 1
        if rows:
            oa.pick_rounds(rows, found)
            break  # 새 이름으로 나왔으면 옛 이름은 안 봄
    return {no: to_row(it) for no, it in found.items()}


def court_units(court, state):
    """법원경매 시군구 목록 (7일마다 새로)."""
    cu = state.get("court_units") or {}
    if cu.get("list") and time.time() - cu.get("t", 0) < 7 * 86400:
        return cu["list"]
    lst = court.all_regions()
    state["court_units"] = {"t": time.time(), "list": lst}
    log(f"법원경매 지역 목록 새로 받음: {len(lst)}곳")
    return lst


def court_unit(court, sd_code, sgg_code):
    rows = court.search(sd_code, sgg_code)
    return {no: to_row(it) for no, it in courtauction.to_items(rows).items()}


def collect(env, state):
    scope = parse_scope(env.get("SEARCH_REGIONS"))
    refresh = float(env.get("SEARCH_REFRESH_HOURS") or 24) * 3600
    budget = Budget(float(env.get("SEARCH_BUDGET_MIN") or 10))
    max_calls = int(env.get("SEARCH_ONBID_MAX_CALLS") or 400)
    units = state.setdefault("units", {})
    now = time.time()

    todo = []  # (마지막 조회 시각, 키, 종류, 인자)
    for sd in scope:
        k = f"o:{sd}"
        todo.append((units.get(k, {}).get("t", 0), k, "onbid", (sd,)))
    court_on = (env.get("SEARCH_COURT") or env.get("COURT_ENABLED") or "Y").upper() != "N"
    court = courtauction.Court() if court_on else None
    if court:
        try:
            for sd_name, sd_cd, sgg_name, sgg_cd in court_units(court, state):
                c = sido_code(sd_name)
                if c in scope:
                    k = f"c:{sd_cd}:{sgg_cd}"
                    u = units.get(k, {})
                    # 매각기일 범위를 넓히기 전(2주만) 받은 지역은 처음 받는 지역처럼 먼저 다시 조회
                    t = u.get("t", 0) if u.get("cv", 0) >= COURT_VER else 0
                    todo.append((t, k, "court", (sd_cd, sgg_cd, c, sgg_name)))
        except courtauction.CourtError as e:
            log(str(e))
            court = None
    # 범위에서 빠진 지역·사라진 시군구는 지움
    keep = {k for _, k, _, _ in todo} | ({k for k in units if k.startswith("c:")} if court is None else set())
    for k in [k for k in units if k not in keep]:
        del units[k]

    # 오래된 지역부터. 처음 받는(아직 없는) 지역끼리는 온비드(시도 17곳, 빠름)를 먼저 → 법원경매 시군구(250곳 안팎, 요청당 2초)는 그 뒤
    todo = sorted((x for x in todo if now - x[0] >= refresh), key=lambda x: (x[0], x[2] == "court", x[1]))
    log(f"새로 조회할 지역 {len(todo)}곳 (범위 {len(scope)}개 시도, 예산 {int(budget.left() / 60)}분)")
    done, onbid_stop, court_stop = 0, False, court is None
    for _, k, kind, args in todo:
        if budget.left() <= 0:
            break
        if (kind == "onbid" and onbid_stop) or (kind == "court" and court_stop):
            continue
        try:
            if kind == "onbid":
                # 지난번 건수로 필요한 호출 수를 어림해, 오늘 남은 한도로 끝까지 못 받을 지역은 내일로 (중간에 끊기면 호출만 낭비)
                need = (len(units.get(k, {}).get("items") or {}) // 50 + 1) * 2
                cnt = state.get("onbid_calls") or {}
                used = cnt.get("n", 0) if cnt.get("day") == today() else 0
                if used + need > max_calls:
                    log(f"온비드 오늘 남은 호출 {max_calls - used}회로는 {SIDO_NAME[args[0]]}(약 {need}회)를 다 못 받아 내일로")
                    onbid_stop = True
                    continue
                items = onbid_unit(env, state, args[0], max_calls)
                if items is None:
                    onbid_stop = True
                    continue
                label = f"온비드 {SIDO_NAME[args[0]]}"
            else:
                items = court_unit(court, args[0], args[1])
                label = f"법원경매 {SIDO_NAME.get(args[2], args[2])} {args[3]}"
        except oa.AlertError as e:
            log(f"온비드 조회 실패 → 이번 실행은 온비드 건너뜀: {e}")
            onbid_stop = True
            continue
        except courtauction.CourtError as e:
            log(f"법원경매 조회 실패 → 이번 실행은 법원경매 건너뜀: {e}")
            court_stop = True
            continue
        units[k] = {"t": time.time(), "sd": args[0] if kind == "onbid" else args[2], "items": items, "cv": COURT_VER}
        done += 1
        log(f"{label}: {len(items)}건")
        if done % 10 == 0:
            write_json(STATE_FILE, state)  # 중간에 끊겨도 받은 만큼은 남게
    left = sum(1 for x in todo if x[1] not in units or units[x[1]].get("t", 0) < now)
    log(f"이번 실행 {done}곳 조회, 남은 곳 {left}곳" + (f", 법원경매 요청 {court.calls}회" if court else ""))
    return done


# ---------------------------------------------------------------- 결과 파일

def build(state, env=None):
    """state → search_out/srch_<시도>.json + srch_meta.json. 내용이 같으면 파일을 다시 쓰지 않는다."""
    os.makedirs(OUT_DIR, exist_ok=True)
    seen = state.setdefault("seen", {})  # 물건번호 → 처음 본 날 (신규 표시용)
    day = today()
    by_sd = {}
    unit_t = {}
    for k, u in (state.get("units") or {}).items():
        if u.get("sd"):
            unit_t.setdefault(u["sd"], []).append(u.get("t", 0))
        for no, r in (u.get("items") or {}).items():
            sd = sido_code(r.get("sd")) or u.get("sd")
            if not sd:
                continue
            seen.setdefault(no, day)
            by_sd.setdefault(sd, {})[no] = dict(r, seen=seen[no])
    # 한 달 넘게 안 보인 물건번호는 잊는다
    live = {no for rows in by_sd.values() for no in rows}
    cutoff = (datetime.now(KST) - timedelta(days=30)).strftime("%Y%m%d")
    for no in [no for no, d in seen.items() if no not in live and d < cutoff]:
        del seen[no]

    meta = {"updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "sido": [], "uses": {}}
    names = set()
    for sd, name in SIDO:
        rows = sorted(by_sd.get(sd, {}).values(), key=lambda r: (r["bgn"] or "9", r["id"]))
        fn = f"srch_{sd}.json"
        names.add(fn)
        body = json.dumps({"sd": sd, "items": rows}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        p = os.path.join(OUT_DIR, fn)
        old = open(p, "rb").read() if os.path.exists(p) else None
        if old != body:
            with open(p + ".tmp", "wb") as f:
                f.write(body)
            safe_replace(p + ".tmp", p)
        ts = unit_t.get(sd) or []
        meta["sido"].append({
            "cd": sd, "name": name, "n": len(rows),
            "onbid": sum(1 for r in rows if r["src"] == "o"), "court": sum(1 for r in rows if r["src"] == "c"),
            "sgg": sorted({r["sgg"].split(" ")[0] for r in rows if r["sgg"]}),
            "oldest": datetime.fromtimestamp(min(ts), KST).strftime("%Y-%m-%d %H:%M") if ts else None,
            "newest": datetime.fromtimestamp(max(ts), KST).strftime("%Y-%m-%d %H:%M") if ts else None,
        })
        for r in rows:
            meta["uses"].setdefault(r["grp"], {}).setdefault(r["use"], 0)
            meta["uses"][r["grp"]][r["use"]] += 1
    meta["total"] = sum(s["n"] for s in meta["sido"])
    # 아직 한 번도 못 받은 지역 (첫 수집 중일 때 화면에 "수집 중"으로 알림)
    scope = parse_scope(env.get("SEARCH_REGIONS")) if env is not None else [c for c, _ in SIDO]
    units = state.get("units") or {}
    pend = {}
    for c in scope:
        if f"o:{c}" not in units:
            pend.setdefault(c, []).append(f"온비드 {SIDO_NAME[c]}")
    for sd_name, sd_cd, sgg_name, sgg_cd in (state.get("court_units") or {}).get("list") or []:
        c = sido_code(sd_name)
        if c in scope and f"c:{sd_cd}:{sgg_cd}" not in units:
            pend.setdefault(c, []).append(f"법원경매 {sd_name} {sgg_name}".strip())
    for s_ in meta["sido"]:
        s_["pending"] = pend.get(s_["cd"], [])
    meta["pending"] = sum(len(v) for v in pend.values())
    write_json(os.path.join(OUT_DIR, "srch_meta.json"), meta)
    return meta


def changed_files(uploaded):
    """search_out/ 에서 지난번 올린 것과 내용이 다른 파일 → [(이름, 바이트, md5)]."""
    out = []
    if not os.path.isdir(OUT_DIR):
        return out
    for fn in sorted(os.listdir(OUT_DIR)):
        if not (fn.startswith("srch_") and fn.endswith(".json")):
            continue
        b = open(os.path.join(OUT_DIR, fn), "rb").read()
        h = hashlib.md5(b).hexdigest()
        if uploaded.get(fn) != h:
            out.append((fn, b, h))
    return out


def main():
    args = sys.argv[1:]
    env, _ = oa.load_settings()
    state = read_json(STATE_FILE, {})
    if "--status" in args:
        # 지역별 마지막 조회 시각·건수. 아직 한 번도 못 받은 지역은 '아직 안 받음'
        units = state.get("units") or {}
        names = {f"o:{c}": f"온비드 {n}" for c, n in SIDO}
        for sd_name, sd_cd, sgg_name, sgg_cd in (state.get("court_units") or {}).get("list") or []:
            names[f"c:{sd_cd}:{sgg_cd}"] = f"법원경매 {sd_name} {sgg_name}".strip()
        want = (args[args.index("--status") + 1] if len(args) > args.index("--status") + 1 else "")
        rows = [(units.get(k, {}).get("t", 0), k, n) for k, n in names.items()]
        for t, k, n in sorted(rows):
            if want and want not in n:
                continue
            got = f"{len(units[k].get('items') or {}):>6}건" if k in units else "  아직 안 받음"
            print(f"{datetime.fromtimestamp(t, KST):%m-%d %H:%M}  {n:<28} {got}" if t else f"{'-':<11}  {n:<28} {got}")
        print(f"받은 지역 {sum(1 for k in names if k in units)} / 전체 {len(names)}"
              f" · 온비드 오늘 호출 {(state.get('onbid_calls') or {}).get('n', 0)}회")
        return
    if (env.get("SEARCH_ENABLED") or "Y").upper() == "N":
        return log("SEARCH_ENABLED=N 이라 건너뜀")
    if "--build" not in args:
        collect(env, state)
    meta = build(state, env)
    write_json(STATE_FILE, state)
    log(f"검색 데이터 {meta['total']:,}건, 아직 못 받은 지역 {meta['pending']}곳 (" + ", ".join(f"{s['name'][:2]} {s['n']}" for s in meta["sido"] if s["n"]) + ")")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
