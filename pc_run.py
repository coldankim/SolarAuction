"""
내 PC에서 수집·알림 실행 (아이비호스팅이 2026.10.22부터 PHP의 프로그램 실행(exec)을 막아 서버에서 못 돌리게 됨)

  python pc_run.py            설정 받기 → onbid_alert.py 실행 → 결과를 서버(대시보드)로 올리기
  python pc_run.py --pull     처음 한 번: 서버의 기록·캐시·카카오 토큰을 PC로 가져오기 (PC 것을 덮어씀)
  python pc_run.py --no-run   실행 없이 올리기만 (점검용)
  python pc_run.py --no-search 물건 검색 데이터 수집(search_collect.py)은 건너뛰기
  python pc_run.py --search    물건 검색 데이터만 수집하고 올리기 (알림 수집 없이)
  python pc_run.py --no-update GitHub 새 코드 확인 없이 실행

시작할 때 GitHub에 병합된 새 코드가 있으면 받아서(auto_update.py) 새 코드로 다시 시작하고,
서버 파일이 바뀌었으면 deploy_server.py도 자동으로 돌린다. (새 코드 확인은 5분마다 따로도 돈다)

Windows 작업 스케줄러가 2시간마다 부른다 (pc_task_install.ps1).
웹 화면에서 바꾼 조회 설정(settings.json)은 실행 때마다 서버에서 받아 온다.
실행 기록: logs/pc_run.log
실행 폴더는 C:/Solar_Notice. 끝날 때마다 mirror.py 로 네이버 웍스 드라이브(W:/내 드라이브/Solar_Notice)에 사본을 맞춘다.
"""
import ftplib
import io
import os
import subprocess
import sys
import time

import auto_update  # 새 코드 받기·서버 배포 (pc_run.lock 공유)
import kepco  # safe_replace

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from deploy_server import read_env  # noqa: E402

SITE = "https://solarnitice.ivyro.net/"
DATA_FILE = "dash_data.json"  # 대시보드 데이터 (서버 앱 폴더의 같은 이름 파일로 올림)
STATE = ["seen_items.json", "state.json", "kepco_cache.json", "landuse_cache.json", "court_cache.json",
         "setback_cache.json"]
UPLOAD = [DATA_FILE] + STATE + ["onbid_alert.log"]
LOG = os.path.join(BASE, "logs", "pc_run.log")
RUN_TIMEOUT = 40 * 60
CY_FILE = "cy_data.json"  # 청약 정보 (cheongyak_collect.py → 서버 cheongyak.php)
CY_TIMEOUT = 15 * 60


SEARCH_TIMEOUT = 25 * 60  # 물건 검색 수집 (search_collect.py 자체 예산은 SEARCH_BUDGET_MIN, 기본 10분)


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    try:
        print(line, flush=True)
    except Exception:
        pass


def rotate_log():
    if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000:
        os.replace(LOG, LOG + ".1")


class Ftp:
    def __init__(self):
        fe = read_env(os.path.join(BASE, "ftp.env"))
        ke = read_env(os.path.join(BASE, "API_key.env"))
        self.app = "/public_html/_app_" + ke["APP_DIR_KEY"]
        for i in range(3):
            try:
                self.f = ftplib.FTP(fe["FTP_HOST"], timeout=60)
                self.f.login(fe["FTP_USER"], fe["FTP_PASS"])
                self.f.encoding = "utf-8"
                return
            except (OSError, ftplib.Error) as e:
                if i == 2:
                    raise
                log(f"FTP 접속 재시도 ({e})")
                time.sleep(20)

    def get(self, name):
        buf = io.BytesIO()
        try:
            self.f.retrbinary(f"RETR {self.app}/{name}", buf.write)
        except ftplib.error_perm:
            return None
        return buf.getvalue()

    def put(self, name, data):
        # 임시 이름으로 올린 뒤 바꿔치기 → 화면이 반쯤 올라간 파일을 읽지 않게
        self.f.storbinary(f"STOR {self.app}/{name}.up", io.BytesIO(data))
        try:
            self.f.delete(f"{self.app}/{name}")
        except ftplib.error_perm:
            pass
        self.f.rename(f"{self.app}/{name}.up", f"{self.app}/{name}")

    def close(self):
        try:
            self.f.quit()
        except Exception:
            pass


def set_local_secret(key, val):
    """API_key.env 의 한 줄만 바꾼다 (값은 로그에 남기지 않음)."""
    p = os.path.join(BASE, "API_key.env")
    lines = open(p, encoding="utf-8-sig").read().splitlines()
    out, done = [], False
    for ln in lines:
        if ln.split("=", 1)[0].strip() == key:
            out.append(f"{key}={val}")
            done = True
        else:
            out.append(ln)
    if not done:
        out.append(f"{key}={val}")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    kepco.safe_replace(p + ".tmp", p)


def pull_all(ftp):
    for name in STATE + ["settings.json"]:
        b = ftp.get(name)
        if b:
            open(os.path.join(BASE, name), "wb").write(b)
            log(f"받음 {name}")
    b = ftp.get(DATA_FILE)
    if b:
        open(os.path.join(BASE, DATA_FILE), "wb").write(b)
        log(f"받음 {DATA_FILE}")
    # 서버가 마지막으로 갱신해 둔 카카오 refresh_token (서버에서 돌 때 바뀌었을 수 있음)
    b = ftp.get(".env.php")
    if b:
        for ln in b.decode("utf-8").splitlines():
            if ln.startswith("KAKAO_REFRESH_TOKEN="):
                set_local_secret("KAKAO_REFRESH_TOKEN", ln.split("=", 1)[1].strip())
                log("카카오 토큰을 서버 것으로 맞춤")


def lock():
    """같은 PC에서 겹쳐 실행되지 않게 (앞 실행이 길어질 때). 자동 업데이트(auto_update.py)와 같은 잠금이라
    업데이트가 잠깐 잡고 있으면 3분까지 기다린다."""
    return auto_update.lock(wait_sec=180)


def self_update(fh, args):
    """GitHub에 새 코드가 있으면 받고(필요하면 서버 배포까지), 코드가 바뀌었으면 새 코드로 다시 실행한다.
    반환: 다시 실행했으면 그 결과 코드, 아니면 None. 업데이트가 실패해도 수집은 지금 코드로 계속한다."""
    try:
        files = auto_update.update()
    except Exception as e:
        log(f"자동 업데이트 확인 실패 (지금 코드로 계속): {type(e).__name__}: {e}")
        files = []
    try:
        auto_update.ensure_task()  # 5분마다 새 코드 확인하는 작업이 없으면 등록
    except Exception as e:
        log(f"{auto_update.TASK_NAME} 등록 확인 실패: {type(e).__name__}: {e}")
    if not files:
        return None
    log("새 코드로 다시 시작")
    auto_update.unlock(fh)
    return subprocess.run([sys.executable, os.path.join(BASE, "pc_run.py"), *args, "--no-update"], cwd=BASE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode


def run_cheongyak():
    """청약 정보 수집 (3시간 간격, 실패해도 알림 수집 결과 업로드에는 영향 없음)."""
    t0 = time.time()
    with open(os.path.join(BASE, "logs", "pc_stdout.log"), "a", encoding="utf-8") as out:
        try:
            rc = subprocess.run([sys.executable.replace("pythonw.exe", "python.exe"), "-u", "cheongyak_collect.py"],
                                cwd=BASE, env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
                                stdout=out, stderr=subprocess.STDOUT, timeout=CY_TIMEOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        except subprocess.TimeoutExpired:
            rc = "시간 초과"
    log(f"청약 수집 끝 (결과 {rc}, {int(time.time() - t0)}초)")


def search_step():
    """물건 검색 페이지 데이터: search_collect.py(시간 예산 안에서 오래된 지역부터) → 바뀐 파일만 서버로.
    실패해도 알림 수집에는 영향 없음."""
    import json
    import search_collect as sc
    t0 = time.time()
    with open(os.path.join(BASE, "logs", "pc_stdout.log"), "a", encoding="utf-8") as out:
        try:
            rc = subprocess.run([sys.executable.replace("pythonw.exe", "python.exe"), "-u", "search_collect.py"],
                                cwd=BASE, env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
                                stdout=out, stderr=subprocess.STDOUT, timeout=SEARCH_TIMEOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        except subprocess.TimeoutExpired:
            rc = "시간 초과"
    log(f"검색 데이터 수집 끝 (결과 {rc}, {int(time.time() - t0)}초)")
    upath = os.path.join(sc.OUT_DIR, "uploaded.json")
    uploaded = sc.read_json(upath, {})
    files = sc.changed_files(uploaded)
    if not files:
        return
    ftp = Ftp()
    try:
        # 물건 파일을 먼저, 목록(meta)은 마지막에 → 화면이 없는 파일을 가리키지 않게
        for fn, b, h in sorted(files, key=lambda x: x[0] == "srch_meta.json"):
            ftp.put(fn, b)
            uploaded[fn] = h
    finally:
        ftp.close()
        with open(upath, "w", encoding="utf-8") as f:
            json.dump(uploaded, f)
    log(f"검색 데이터 올림: {len(files)}개 ({sum(len(b) for _, b, _ in files) // 1024:,}KB)")


def main():
    rotate_log()
    fh = lock()
    if not fh:
        return log("이미 실행 중이라 건너뜀")
    args = sys.argv[1:]
    if "--no-update" not in args:
        rc = self_update(fh, args)
        if rc is not None:
            if rc:
                sys.exit(rc)
            return
    if "--search" in args:  # 물건 검색 데이터만 (수집 + 올리기)
        search_step()
        return log("검색 데이터만 실행 완료")
    ftp = Ftp()
    try:
        if "--pull" in args:
            pull_all(ftp)
            return log("서버 기록 가져오기 완료")
        b = ftp.get("settings.json")  # 웹 화면에서 바꾼 조회 설정
        if b:
            open(os.path.join(BASE, "settings.json"), "wb").write(b)
    finally:
        ftp.close()  # 실행이 길어 FTP 연결이 끊기므로 닫았다가 다시 연다

    if "--no-run" not in args:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                   SOLAR_DATA_FILE=DATA_FILE, LINK_URL=SITE)
        log("수집 시작")
        t0 = time.time()
        with open(os.path.join(BASE, "logs", "pc_stdout.log"), "a", encoding="utf-8") as out:
            try:
                rc = subprocess.run([sys.executable.replace("pythonw.exe", "python.exe"), "-u", "onbid_alert.py"],
                                    cwd=BASE, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=RUN_TIMEOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
            except subprocess.TimeoutExpired:
                rc = "시간 초과"
        log(f"수집 끝 (결과 {rc}, {int(time.time() - t0)}초)")
        run_cheongyak()

    ftp = Ftp()
    try:
        for name in UPLOAD + [CY_FILE]:
            p = os.path.join(BASE, name)
            if os.path.exists(p):
                ftp.put(name, open(p, "rb").read())
        log("서버로 올림: " + ", ".join(n for n in UPLOAD + [CY_FILE] if os.path.exists(os.path.join(BASE, n))))
    finally:
        ftp.close()
    if "--no-run" not in args and "--no-search" not in args:
        try:
            search_step()
        except Exception as e:  # 검색 페이지 데이터는 알림과 별개라 실패해도 계속
            log(f"검색 데이터 실패: {type(e).__name__}: {e}")
    try:
        import mirror
        n, bad = mirror.mirror()
        log(f"웍스 드라이브 사본: {n}개 복사" + (f", 실패 {len(bad)}개: {', '.join(bad[:5])}" if bad else ""))
    except Exception as e:  # 사본은 보관용이라 실패해도 수집 결과에는 영향 없음
        log(f"웍스 드라이브 사본 실패: {type(e).__name__}: {e}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # 작업 스케줄러에서는 화면이 없으니 로그로 남긴다
        log(f"오류: {type(e).__name__}: {e}")
        sys.exit(1)
