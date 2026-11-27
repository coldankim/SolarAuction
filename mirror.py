"""
실행 폴더(C:\\Solar_Notice) → 네이버 웍스 드라이브(W:\\내 드라이브\\Solar_Notice) 사본 맞추기

  python mirror.py          바뀐 파일만 복사 (pc_run.py 가 수집 끝날 때마다 부름)
  python mirror.py --all    전체를 다시 확인해 다른 것은 모두 복사

웍스 드라이브는 여러 파일을 한꺼번에 쓰거나 이름을 바꾸면 내용이 다른 파일 것으로 바뀌는 일이 있어서
(2026-11) 거기서 직접 실행하지 않고, 이 스크립트가 한 번에 한 파일씩 쓰고 다시 읽어 확인한다.
웍스 쪽 사본은 보기·보관용이다. 파일 수정은 C:\\Solar_Notice 에서 할 것 (웍스에서 고친 것은 덮어써진다).
지난번에 복사한 파일의 크기·수정 시각은 logs/mirror_state.json 에 적어 두고, 그 뒤 바뀐 것만 복사한다.
"""
import hashlib
import json
import os
import shutil
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DEST = "W:\\내 드라이브\\Solar_Notice"
STATE = os.path.join(BASE, "logs", "mirror_state.json")
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIX = (".tmp", ".lock", ".terabox.uploading.cfg")


def _md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _copy_checked(src, dst):
    """한 파일 복사 후 다시 읽어 같은지 확인. 다르면 두 번 더 시도. 반환: 성공 여부"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    want = _md5(src)
    for _ in range(3):
        try:
            shutil.copyfile(src, dst)
            if _md5(dst) == want:
                return True
        except OSError:
            pass
        time.sleep(2)
    return False


def mirror(full=False):
    """반환: (복사한 수, 실패한 경로 목록)"""
    if not os.path.isdir(os.path.dirname(DEST)):
        return 0, ["웍스 드라이브(W:)가 연결되어 있지 않음"]
    try:
        old = {} if full else json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    new, copied, failed = {}, 0, []
    for root, dirs, files in os.walk(BASE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(SKIP_SUFFIX):
                continue
            src = os.path.join(root, name)
            rel = os.path.relpath(src, BASE)
            if rel == os.path.relpath(STATE, BASE):
                continue
            st = os.stat(src)
            sig = [st.st_size, int(st.st_mtime)]
            dst = os.path.join(DEST, rel)
            same = old.get(rel) == sig
            if full:
                same = os.path.exists(dst) and os.path.getsize(dst) == st.st_size and _md5(dst) == _md5(src)
            if not same:
                if _copy_checked(src, dst):
                    copied += 1
                else:
                    failed.append(rel)
                    continue
            new[rel] = sig
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False)
    return copied, failed


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    n, bad = mirror("--all" in sys.argv)
    print(f"웍스 드라이브 사본: {n}개 복사, 실패 {len(bad)}개")
    for b in bad[:20]:
        print("  실패:", b)
