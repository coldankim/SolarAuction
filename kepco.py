"""
한전 전력데이터 개방포털 - 분산전원연계정보(계통 여유용량) 조회

주소(법정동 시도/시군구 코드 + 읍면동/리/지번)로 변전소·주변압기·배전선로(DL) 여유용량(kW)을 조회한다.
한전 데이터는 지번 단위로 없는 경우가 많아서 지번 → 리 → 읍면동 순서로 넓혀 가며 조회하고,
어느 단위에서 찾았는지(level)를 함께 돌려준다.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

KEPCO_BASE = "https://bigdata.kepco.co.kr/"
DGEN_PATH = "openapi/v1/dispersedGeneration.do"
CODE_PATH = "openapi/v1/commonCode.do"
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kepco_cache.json")
CACHE_TTL = 20 * 3600  # 같은 주소는 하루 한 번만 조회
MIN_INTERVAL = 1.0  # 초. 한전 API 연속 호출 제한 대응
STALE_TTL = 90 * 86400  # 한전이 응답하지 않을 때 대신 쓸 예전 조회 결과 인정 기간
KEEP_TTL = 400 * 86400  # 파일에 남겨 두는 기간. 한전 중단이 길어져도 서버 주소 검색에서 참고 값으로 쓴다 (알림 판정에는 STALE_TTL까지만)

# 한전이 200으로 오류만 돌려줄 때 쓰는 키 이름 (정상 응답에는 data가 있다)
ERR_KEYS = ("errMsg", "errorMsg", "error", "message", "resultMsg", "resultCode", "errCd", "msg")

LEVEL_NAME = {"jibun": "지번", "li": "리 단위", "emd": "읍면동 단위"}


class KepcoError(Exception):
    pass


def safe_replace(tmp, path):
    """tmp → path 교체. 구글 드라이브·TeraBox가 파일을 잡고 있으면 거부되므로 잠깐씩 기다렸다 다시,
    끝내 안 되면 내용을 직접 덮어쓴다."""
    for _ in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(1)
    with open(tmp, "rb") as f:
        data = f.read()
    with open(path, "wb") as f:
        f.write(data)
    try:
        os.remove(tmp)
    except OSError:
        pass


class Kepco:
    def __init__(self, api_key, proxy_url=None, proxy_token=None):
        self.api_key = api_key
        # GitHub Actions(해외)에서는 한전이 연속 호출을 끊어서 국내 중계(relay)를 거친다
        self.proxy_url = proxy_url
        self.proxy_token = proxy_token
        self.cache = {}
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, encoding="utf-8") as f:
                self.cache = json.load(f)
        self.calls = 0
        self._last = 0.0
        self.down = None  # 한전 서버가 응답하지 않으면 그 이유. 이번 실행에서는 더 묻지 않는다
        self.ok = 0  # 이번 실행에서 한전이 정상 응답한 횟수 (복구 감지용)
        # 한전 서버는 응답하는데 조회를 거부하면 그 이유 (재개 뒤 인증키 재발급이 필요할 때 등)
        self.rejected = None

    def save(self):
        now = time.time()
        self.cache = {k: v for k, v in self.cache.items() if now - v["t"] < KEEP_TTL}
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.cache, f, ensure_ascii=False)
        safe_replace(tmp, CACHE_FILE)

    def _query(self, metro, city, emd, li=None, jibun=None):
        """한 번 조회. 데이터 없으면 [] (한전은 404로 응답), 통신 오류면 KepcoError."""
        key = "|".join([metro, city, emd, li or "", jibun or ""])
        hit = self.cache.get(key)
        if hit and time.time() - hit["t"] < CACHE_TTL:
            return hit["rows"]
        params = {"metroCd": metro, "cityCd": city, "addrLidong": emd,
                  "apiKey": self.api_key, "returnType": "json"}
        if li:
            params["addrLi"] = li
        if jibun:
            params["addrJibun"] = jibun
        try:
            rows = self._get(DGEN_PATH, params)
        except KepcoError:
            if hit and time.time() - hit["t"] < STALE_TTL:  # 한전이 안 될 때는 예전 결과라도 쓴다
                return hit["rows"]
            raise
        self.cache[key] = {"t": time.time(), "rows": rows}
        return rows

    def _url(self, path, params):
        if self.proxy_url:
            q = {"host": "kepco", "path": path, "token": self.proxy_token, **params}
            return f"{self.proxy_url}?{urllib.parse.urlencode(q)}"
        return f"{KEPCO_BASE}{path}?{urllib.parse.urlencode(params)}"

    def _reject(self, why):
        """서버는 살아 있는데 키·권한 문제로 거부 → 이번 실행에서는 더 묻지 않는다."""
        self.rejected = why
        self.down = f"한전 조회 거부: {why}"
        raise KepcoError(self.down)

    def _get(self, path, params):
        # 한전은 연속 호출이 빠르면 401이나 연결 끊김으로 응답한다 → 호출 간격을 두고, 쉬었다가 재시도
        if self.down:
            raise KepcoError(f"한전 서버 접속 안 됨 (이번 실행 중 건너뜀): {self.down}")
        url = self._url(path, params)
        # 한전은 Accept: application/json 이면 406, 중계 호스팅은 Accept 없으면 403 → */*
        req = urllib.request.Request(url, headers={"Accept": "*/*", "User-Agent": "SolarAuction/1.0"})
        last = ""
        conn_fail = 0
        codes = []
        for wait in (0, 5, 15, 30):
            if conn_fail >= 2:  # 연결 자체가 두 번 안 되면 한전 측 중단으로 보고 그만 묻는다
                self.down = last
                raise KepcoError(f"한전 서버 접속 안 됨: {last}")
            if wait:
                time.sleep(wait)
            gap = MIN_INTERVAL - (time.time() - self._last)
            if gap > 0:
                time.sleep(gap)
            self._last = time.time()
            self.calls += 1
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    if "503.html" in r.geturl():  # 한전 점검 안내 화면으로 넘어감
                        self.down = "한전 서비스 중단(점검 안내 화면)"
                        raise KepcoError(f"한전 서버 접속 안 됨: {self.down}")
                    body = r.read().decode("utf-8", "replace")
                    try:
                        js = json.loads(body)
                    except ValueError:
                        if "점검" in body or "503" in body[:2000]:  # 주소만 다른 점검 안내 화면
                            self.down = "한전 서비스 중단(점검 안내 화면)"
                            raise KepcoError(f"한전 서버 접속 안 됨: {self.down}")
                        # 재개 뒤 로그인·안내 화면(HTML)으로 넘어가는 경우 등
                        self._reject(f"JSON이 아닌 응답 ({r.geturl()[:80]}): {body[:120]!r}")
                    if not isinstance(js, dict):
                        self._reject(f"알 수 없는 응답: {body[:120]!r}")
                    if "data" not in js and any(k in js for k in ERR_KEYS):
                        # 200인데 오류 메시지만 온 경우 (인증키 만료·미승인 등). 빈 결과로 캐시하면 안 된다
                        self._reject(f"오류 응답: {body[:200]}")
                    data = js.get("data") or []
                    self.ok += 1
                    return data
            except urllib.error.HTTPError as e:
                if e.code == 404:  # 해당 주소 데이터 없음
                    self.ok += 1
                    return []
                if e.code == 503 or "503.html" in (e.geturl() or ""):
                    # 한전 전체 점검(2026-11 개인정보 유출 뒤 중단 등) → 재시도해도 소용없어 이번 실행에서는 그만 묻는다
                    self.down = "한전 서비스 중단(503)"
                    raise KepcoError(f"한전 서버 접속 안 됨: {self.down}")
                if e.code == 403:  # 권한 없음 → 재시도해도 같다
                    self._reject(f"HTTP 403 {e.read()[:150]!r}")
                if e.code not in (401, 429, 502, 503, 504):
                    raise KepcoError(f"한전 API 오류 {e.code}: {e.read()[:200]!r}")
                last = f"HTTP {e.code}"
                codes.append(e.code)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                last = str(e)  # 연결 끊김·시간 초과 → 재시도
                conn_fail += 1
            except ValueError as e:
                raise KepcoError(f"한전 API 응답 해석 실패: {e}")
        if codes and all(c == 401 for c in codes) and len(codes) == 4:
            # 1분 가까이 쉬어도 계속 401이면 호출 제한이 아니라 인증키 문제로 본다
            self._reject("HTTP 401이 계속됨 (인증키 만료·재발급 필요 추정)")
        raise KepcoError(f"한전 API 접속 실패 (재시도 4회): {last}")

    def lookup(self, metro, city, emd, li=None, jibun=None):
        """지번 → 리 → 읍면동 순서로 조회. 반환: (level, rows) 또는 (None, [])"""
        # 시가 구로 나뉜 곳(예: 화성시 591/593)은 한전이 옛 시 코드(590)를 쓰는 경우가 있어 둘 다 시도
        cities = [city] + ([city[:2] + "0"] if city[2] != "0" else [])
        # 한전은 옛 행정구역 이름을 쓰는 곳이 있다 (예: 향남읍 → 향남면)
        emds = [emd] + ([emd[:-1] + "면"] if emd.endswith("읍") else [])
        steps = []
        if jibun:
            steps.append(("jibun", li, jibun))
        if li:
            steps.append(("li", li, None))
        steps.append(("emd", None, None))
        for level, l, j in steps:
            for c in cities:
                for e in emds:
                    rows = self._query(metro, c, e, l, j)
                    if rows:
                        return level, rows
        return None, []

    def city_code(self, sido, sgg):
        """PNU가 없는 물건용: 시도명/시군구명 → 법정동 (시도코드, 시군구코드). 못 찾으면 None."""
        codes = self.cache.get("__codes__")
        if not codes or time.time() - codes["t"] > 30 * 86400:
            rows = {}
            for ty in ("lglDngMetroCd", "lglDngCityCd"):
                rows[ty] = self._get(CODE_PATH, {"codeTy": ty, "apiKey": self.api_key, "returnType": "json"})
            codes = {"t": time.time(), "rows": rows}
            self.cache["__codes__"] = codes
        metro = next((r["code"] for r in codes["rows"]["lglDngMetroCd"] if r.get("codeNm") == sido), None)
        if not metro:
            return None
        cands = [r for r in codes["rows"]["lglDngCityCd"] if r.get("uppoCd") == metro]
        for name in (sgg, (sgg or "").split(" ")[0]):  # '화성시 만세구' 없으면 '화성시'
            hit = next((r["code"] for r in cands if r.get("codeNm") == name), None)
            if hit:
                return metro, hit
        return None


def to_kw(v):
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return 0


def summarize(level, rows, min_kw, good_kw):
    """rows(선로별) → 판정. 한 선로의 가용량 = min(변전소, 변압기, DL 여유)."""
    if not rows:
        return {"grade": "none", "label": "계통 조회불가"}
    lines = []
    for r in rows:
        v1, v2, v3 = to_kw(r.get("vol1")), to_kw(r.get("vol2")), to_kw(r.get("vol3"))
        lines.append({"avail": min(v1, v2, v3), "subst": r.get("substNm"), "dl": r.get("dlNm"),
                      "vol1": v1, "vol2": v2, "vol3": v3})
    lines.sort(key=lambda x: x["avail"], reverse=True)
    best, worst = lines[0], lines[-1]
    ok = sum(1 for x in lines if x["avail"] >= min_kw)
    if best["avail"] >= good_kw:
        grade, label = "good", f"계통 {good_kw}kW+"
    elif best["avail"] >= min_kw:
        grade, label = "ok", f"계통 {min_kw}kW+"
    else:
        grade, label = "fail", "계통 부족"
    return {
        "grade": grade, "label": label, "level": level, "levelName": LEVEL_NAME.get(level, ""),
        "best": best["avail"], "worst": worst["avail"], "lines": len(lines), "okLines": ok,
        "subst": best["subst"], "dl": best["dl"],
        "vol": [best["vol1"], best["vol2"], best["vol3"]],
    }


ADDR_RE = re.compile(r"(\S+[읍면동가])\s+(?:(\S+리)\s+)?(산?\s?\d+(?:-\d+)?)")


def parse_address(name, emd_hint=None):
    """온비드 물건명(주소)에서 읍면동, 리, 지번 추출. 산 지번은 한전 지번 조회가 안 되므로 None."""
    m = ADDR_RE.search(name or "")
    if not m:
        return emd_hint, None, None
    emd, li, jibun = m.groups()
    jibun = jibun.replace(" ", "")
    if jibun.startswith("산"):
        jibun = None  # 산65와 65는 다른 필지라 '산'만 떼고 조회하면 엉뚱한 땅이 됨
    return emd or emd_hint, li, jibun


def check():
    """python kepco.py --check : 인증키로 한전에 한 번 물어보고 상태를 알려 준다 (재발급 키 확인용)."""
    import onbid_alert
    env, _ = onbid_alert.load_settings()
    kp = Kepco(env["KEPCO_API_KEY"])
    print("한전 전력데이터 개방포털에 확인 중...")
    try:
        rows = kp._get(CODE_PATH, {"codeTy": "lglDngMetroCd", "apiKey": kp.api_key, "returnType": "json"})
    except KepcoError as e:
        if kp.rejected:
            print(f"[거부] 한전 서버는 열렸지만 조회를 거부합니다: {kp.rejected}")
            print("  → bigdata.kepco.co.kr에서 인증키를 다시 받아 API_key.env의 KEPCO_API_KEY를 바꾸세요.")
        else:
            print(f"[중단] {e}")
            print("  → 아직 한전 서비스가 재개되지 않았습니다.")
        return 1
    if not rows:
        print("[확인 필요] 응답은 왔지만 시도 코드가 비어 있습니다.")
        return 1
    print(f"[정상] 한전 조회 됩니다. (시도 코드 {len(rows)}개 받음)")
    return 0


if __name__ == "__main__":
    import sys
    if "--check" in sys.argv:
        sys.exit(check())
    print("사용법: python kepco.py --check")
