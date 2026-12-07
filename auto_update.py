"""
GitHub에 병합된 새 코드를 PC(C:/Solar_Notice)에 자동으로 받아 오고, 필요하면 서버에도 배포한다.

  pythonw auto_update.py      작업 스케줄러(SolarAuction_Update)가 5분마다 부름. 새 코드가 없으면 조용히 끝남
  python auto_update.py --now 지금 바로 확인 (update_now.bat 더블클릭과 같음, 결과를 화면에 보여 줌)

하는 일
  1) git fetch → GitHub main이 PC보다 앞서 있으면 git merge --ff-only (= 안전한 git pull)
     - PC에서 직접 고친 파일과 겹치거나, PC에만 있는 커밋이 있으면 아무것도 바꾸지 않고 건너뛴다 (로그·텔레그램으로 알림)
     - .gitignore 된 파일(API_key.env, ftp.env, 기록·캐시)은 git이 건드리지 않는다
  2) 마지막 배포 뒤 server/·docs/ 등 서버 파일이 바뀌었으면 deploy_server.py 실행 (실패하면 다음 확인 때 다시)
  3) 텔레그램으로 "업데이트 반영" 또는 "업데이트 실패"를 알린다 (같은 실패는 한 번만)

pc_run.py와 같은 잠금(pc_run.lock)을 써서 수집 중에는 건너뛴다 (수집이 끝난 뒤 5분 안에 반영).
pc_run.py도 시작할 때 같은 확인을 하고, 코드가 바뀌었으면 새 코드로 다시 시작한다.
기록: logs/pc_run.log ("[업데이트]"로 시작), 배포 출력은 logs/pc_stdout.log, 상태는 logs/update_state.json
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(BASE, "logs", "pc_run.log")
STATE = os.path.join(BASE, "logs", "update_state.json")
BRANCH = "main"
TASK_NAME = "SolarAuction_Update"
TASK_MINUTES = 5
# 이 파일들이 바뀌면 서버에 다시 배포한다
DEPLOY_PREFIX = ("server/", "docs/")
DEPLOY_FILES = {"deploy_server.py", "sgg_map.json", "config.env", "setback_rules.json"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SHOW = False  # --now 일 때 화면에도 출력


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [업데이트] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if SHOW:
        try:
            print(msg, flush=True)
        except Exception:
            pass


def python_exe(windowless=False):
    exe = sys.executable
    if windowless:
        return exe.replace("python.exe", "pythonw.exe") if exe.lower().endswith("python.exe") else exe
    return exe.replace("pythonw.exe", "python.exe")


# ---------------------------------------------------------------- 잠금 (pc_run.py와 공유)

def lock(wait_sec=0):
    """pc_run.lock을 잡는다. 못 잡으면 None. wait_sec 동안은 몇 초 간격으로 다시 시도."""
    import msvcrt
    end = time.time() + wait_sec
    while True:
        fh = open(os.path.join(BASE, "pc_run.lock"), "a+")
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return fh
        except OSError:
            fh.close()
            if time.time() >= end:
                return None
            time.sleep(5)


def unlock(fh):
    if fh:
        try:
            fh.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 상태·알림

def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def telegram(text):
    """텔레그램 알림 (키는 API_key.env에서 읽기만 하고 로그에 남기지 않음). 실패해도 무시."""
    try:
        from deploy_server import read_env
        kp = os.path.join(BASE, "API_key.env")
        if not os.path.exists(kp):
            return
        ke = read_env(kp)
        tok, chat = ke.get("TELEGRAM_BOT_TOKEN"), ke.get("TELEGRAM_CHAT_ID")
        if not (tok and chat):
            return
        body = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
        urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=body),
                               timeout=20).read()
    except Exception as e:
        log(f"텔레그램 알림 실패: {type(e).__name__}")


def problem(st, key, msg):
    """문제를 로그에 남기고, 같은 문제(key)는 텔레그램으로 한 번만 알린다."""
    if st.get("notified") != key:
        log(msg)  # --now 이면 화면에도 나옴
        telegram("[태양광 공매 알림] 자동 업데이트 문제\n" + msg)
        st["notified"] = key
        write_state(st)
    elif SHOW:
        print(msg, flush=True)


# ---------------------------------------------------------------- git

def git_exe():
    g = shutil.which("git")
    if g:
        return g
    for p in (r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files (x86)\Git\cmd\git.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\Git\cmd\git.exe")):
        if os.path.exists(p):
            return p
    return None


def git(*args, timeout=90):
    """(성공 여부, 출력) — 비밀번호를 묻는 창이 뜨지 않게 한다."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", LC_ALL="C")
    try:
        r = subprocess.run([git_exe(), *args], cwd=BASE, env=env, capture_output=True, timeout=timeout,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"{type(e).__name__}: {e}"
    out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    return r.returncode == 0, out


def rev(name):
    ok, out = git("rev-parse", "--verify", "-q", name + "^{commit}")
    return out.splitlines()[-1].strip() if ok and out else None


def changed_files(old, new):
    ok, out = git("diff", "--name-only", old, new)
    return [x.strip() for x in out.splitlines() if x.strip()] if ok else None


def needs_deploy(files):
    return any(f.startswith(DEPLOY_PREFIX) or f in DEPLOY_FILES for f in files)


def pull(st):
    """GitHub main을 받아 온다. 반환: (이전 커밋, 새 커밋, 바뀐 파일 목록) 또는 None(바뀐 것 없음/건너뜀)."""
    if not git_exe():
        problem(st, "no-git", "git 프로그램을 찾지 못해 자동 업데이트를 못 합니다 (Git for Windows 설치 확인).")
        return None
    ok, out = git("fetch", "-q", "origin", BRANCH)
    if not ok:  # 인터넷이 잠깐 끊긴 경우 등: 다음 확인 때 다시 (알림은 보내지 않음)
        log(f"GitHub 확인 실패 (다음에 다시 시도): {out[-200:]}")
        return None
    head, remote = rev("HEAD"), rev(f"origin/{BRANCH}")
    if not head or not remote or head == remote:
        if SHOW:
            print("새 코드가 없습니다 (이미 최신).", flush=True)
        return None
    ok, branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch.strip() != BRANCH:
        problem(st, f"branch:{branch.strip()}:{remote}",
                f"PC 폴더가 '{branch.strip()}' 브랜치에 있어 자동 업데이트를 건너뜁니다. ({BRANCH}로 돌려야 함)")
        return None
    if not git("merge-base", "--is-ancestor", "HEAD", remote)[0]:
        problem(st, f"diverged:{remote}",
                "PC에만 있는 커밋이 있어 자동 업데이트를 건너뜁니다. (PC에서 직접 커밋한 것이 있는지 확인 필요)")
        return None
    ok, out = git("merge", "--ff-only", "-q", remote)
    if not ok:  # PC에서 직접 고친 파일과 겹치면 git이 아무것도 바꾸지 않고 멈춘다
        files = [ln.strip() for ln in out.splitlines() if ln.startswith(("\t", "    "))]
        problem(st, f"merge:{remote}",
                "PC에서 직접 고친 파일이 새 코드와 겹쳐 자동 업데이트를 건너뜁니다."
                + (f"\n겹친 파일: {', '.join(files[:10])}" if files else f"\n{out[-300:]}"))
        return None
    files = changed_files(head, remote) or []
    log(f"새 코드 받음 {head[:7]} → {remote[:7]} ({len(files)}개 파일: {', '.join(files[:8])}"
        + (" …" if len(files) > 8 else "") + ")")
    st.pop("notified", None)
    write_state(st)
    return head, remote, files


def deploy_if_needed(st):
    """마지막 배포 뒤 서버 파일이 바뀌었으면 deploy_server.py 실행. 반환: None(필요 없음) / True / False"""
    head = rev("HEAD")
    last = st.get("deployed")
    if last == head:
        return None
    if last and git("merge-base", "--is-ancestor", last, head)[0]:
        files = changed_files(last, head)
        if files is not None and not needs_deploy(files):
            st["deployed"] = head  # 서버와 상관없는 변경 (PC 수집 코드 등)
            write_state(st)
            return None
    # 처음 실행이거나 서버 파일이 바뀜 → 배포
    log("서버 배포 시작 (deploy_server.py)")
    t0 = time.time()
    os.makedirs(os.path.join(BASE, "logs"), exist_ok=True)
    with open(os.path.join(BASE, "logs", "pc_stdout.log"), "a", encoding="utf-8") as out:
        out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} deploy_server.py (자동 업데이트) =====\n")
        out.flush()
        try:
            rc = subprocess.run([python_exe(), "-u", "deploy_server.py"], cwd=BASE,
                                env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
                                stdout=out, stderr=subprocess.STDOUT, timeout=15 * 60,
                                creationflags=NO_WINDOW).returncode
        except subprocess.TimeoutExpired:
            rc = "시간 초과"
    if rc == 0:
        log(f"서버 배포 완료 ({int(time.time() - t0)}초)")
        st["deployed"] = head
        st.pop("notified", None)
        write_state(st)
        return True
    problem(st, f"deploy:{head}", f"서버 배포(deploy_server.py)가 실패했습니다 (결과 {rc}). "
                                  "5분 뒤 다시 시도합니다. 자세한 내용: logs/pc_stdout.log")
    return False


def update():
    """잠금을 잡은 상태에서 부른다. 반환: 받은 파일 목록 (새 코드가 없으면 빈 목록)."""
    st = read_state()
    got = pull(st)
    files = got[2] if got else []
    deployed = deploy_if_needed(st)
    if got:
        msg = f"[태양광 공매 알림] 새 코드 반영 완료 ({got[1][:7]}, 파일 {len(files)}개)"
        if deployed is True:
            msg += "\n서버(화면)에도 배포했습니다."
        elif deployed is False:
            msg += "\n서버 배포는 실패해 다시 시도합니다."
        telegram(msg)
    elif deployed is True and SHOW:
        print("서버 배포를 했습니다.", flush=True)
    return files


# ---------------------------------------------------------------- 작업 스케줄러 (5분마다)

def ensure_task():
    """SolarAuction_Update 작업이 없으면 등록한다 (현재 사용자 권한, 관리자 불필요). 반환: 새로 등록했는지."""
    if os.name != "nt":
        return False
    q = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True, creationflags=NO_WINDOW)
    if q.returncode == 0:
        return False
    tr = f'"{python_exe(windowless=True)}" "{os.path.join(BASE, "auto_update.py")}"'
    r = subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/TR", tr, "/SC", "MINUTE", "/MO", str(TASK_MINUTES),
                        "/F"], capture_output=True, creationflags=NO_WINDOW)
    if r.returncode == 0:
        log(f"작업 스케줄러에 {TASK_NAME} 등록 ({TASK_MINUTES}분마다 새 코드 확인)")
        return True
    log(f"{TASK_NAME} 등록 실패: {(r.stdout + r.stderr).decode('cp949', 'replace').strip()[-200:]}"
        " → 관리자 PowerShell에서 pc_task_install.ps1 실행")
    return False


def main():
    global SHOW
    SHOW = "--now" in sys.argv
    if SHOW:
        print("GitHub에서 새 코드를 확인합니다...", flush=True)
    fh = lock(wait_sec=120 if SHOW else 0)
    if not fh:  # 수집(pc_run.py)이 도는 중: 끝난 뒤 다음 확인 때 반영
        if SHOW:
            print("지금 수집 중이라 기다렸지만 끝나지 않았습니다. 수집이 끝나면 5분 안에 자동으로 반영됩니다.")
        return
    try:
        files = update()
        if SHOW and ensure_task():
            print(f"5분마다 자동으로 확인하는 작업({TASK_NAME})을 등록했습니다.", flush=True)
        if SHOW and files:
            print(f"새 코드 {len(files)}개 파일을 받았습니다:\n  " + "\n  ".join(files[:30]), flush=True)
    finally:
        unlock(fh)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"오류: {type(e).__name__}: {e}")
        if SHOW:
            print(f"오류: {type(e).__name__}: {e}")
        sys.exit(1)
