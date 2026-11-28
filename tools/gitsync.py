"""여러 컴퓨터에서 러너를 돌릴 때의 저장소 맞추기 (A 컴퓨터에서 돌리다 B 컴퓨터에서 이어 돌려도, 동시에 돌려도 안전하게).

원칙
1. **시험지 맡기(claim)** — 시작 전에 큐의 그 시험지에 `owner`(컴퓨터 이름)·`claimed_at` 을 적어 push 한다.
   push 가 성공한 컴퓨터만 그 시험지를 한다. 다른 컴퓨터는 `owner` 가 남이고 CLAIM_HOURS 안이면 건너뛴다.
   (맡은 컴퓨터가 꺼져 버려도 CLAIM_HOURS 가 지나면 다른 컴퓨터가 이어 받는다.)
2. **늘 최신 위에 다시 적용** — 올릴 때마다 원격 main 을 받아 그 위에 '바꿀 내용'을 다시 적용하고 push 한다.
   그사이 다른 컴퓨터가 먼저 올렸으면(push 거절) 처음부터 다시. 그래서 문항 파일(problems.src.json)이 겹쳐 쓰여도 충돌이 없다.
3. **멈출 때도 올린다** — 사용 한도·마감으로 멈추면 그때까지의 문항별 상태를 올리고 맡기를 풀어, 다른 컴퓨터가 이어 한다.

러너 전용 폴더에서만 쓴다: 원격에 맞추느라 `git reset --hard` 를 하므로, 손으로 고친 파일이 있으면 시작하지 않는다(check_clean).
"""

import datetime as dt
import json
import os
import platform
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "analysis-team/queue.json"
HOST = os.environ.get("RUNNER_HOST") or platform.node() or "unknown"
CLAIM_HOURS = 6
RETRIES = 5
# 러너가 스스로 바꾸는 곳 — 여기 말고 바뀐 파일이 있으면 손으로 고친 것으로 보고 멈춘다
MANAGED = ("analysis-team/state/", "analysis-team/log/", "analysis-team/queue.json", "data/", "site/data/", "review/")


def git(*args, check=True) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[-300:]}")
    return r


def now_iso() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="minutes")


def check_clean() -> list[str]:
    """러너가 관리하지 않는 파일 중 바뀐 것 (있으면 reset 으로 날아가므로 시작하지 않는다)."""
    out = git("status", "--porcelain").stdout.splitlines()
    # 추적하지 않는 새 파일(??)은 reset --hard 가 지우지 않으므로 괜찮다 — 추적 중인 파일을 고친 것만 막는다
    return [l[3:] for l in out if l[3:] and not l.startswith("??") and not l[3:].startswith(MANAGED)]


def sync() -> None:
    """원격 main 과 똑같이 맞춘다 (관리 파일의 로컬 변경은 버림 — 필요한 건 메모리에서 다시 적용)."""
    git("fetch", "-q", "origin", "main")
    git("reset", "-q", "--hard", "origin/main")


def push_change(msg: str, apply, verify=None) -> bool:
    """최신 원격 위에 apply() 를 적용 → (verify() 통과하면) 커밋 → push. 거절되면 다시. 바뀐 게 없으면 True."""
    for i in range(RETRIES):
        sync()
        if apply() is False:
            return False
        if verify and not verify():
            sync()
            raise RuntimeError("검증(빌드·테스트) 실패 — 반영하지 않음")
        git("add", "-A", *[m.rstrip("/") for m in MANAGED])
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            return True
        git("-c", f"user.name=기출 러너 ({HOST})", "-c", "user.email=runner@gichul.hsorbit.uk",
            "commit", "-q", "-m", msg + f"\n\n러너: {HOST}\nCo-Authored-By: Claude <noreply@anthropic.com>")
        if git("push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            return True
        time.sleep(2 + 3 * i)  # 다른 컴퓨터가 먼저 올림 — 받아서 다시
    raise RuntimeError(f"push 가 {RETRIES}번 거절됨")


def load_queue() -> dict:
    return json.loads(QUEUE.read_text(encoding="utf-8"))


def save_queue(q: dict) -> None:
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def claimable(it: dict) -> bool:
    if it["status"] not in ("todo", "doing"):
        return False
    owner, at = it.get("owner"), it.get("claimed_at")
    if not owner or owner == HOST or not at:
        return True
    age_h = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(at)).total_seconds() / 3600
    return age_h > CLAIM_HOURS


def claim(exam_id: str) -> bool:
    """이 시험지를 맡는다. 다른 컴퓨터가 먼저 맡았으면 False."""
    ok = {"v": False}

    def apply():
        q = load_queue()
        it = next((x for x in q["items"] if x["id"] == exam_id), None)
        if not it or not claimable(it):
            ok["v"] = False
            return False
        it.update(status="doing", owner=HOST, claimed_at=now_iso())
        save_queue(q)
        ok["v"] = True

    push_change(f"러너: {exam_id} 맡음", apply)
    return ok["v"]


def release(exam_id: str, extra=None) -> None:
    """멈출 때 — 맡기를 풀고(상태는 doing 유지) 그때까지의 문항별 상태를 올린다. extra() 로 상태 파일을 다시 쓴다."""
    def apply():
        if extra:
            extra()
        q = load_queue()
        for it in q["items"]:
            if it["id"] == exam_id and it.get("owner") == HOST:
                it.pop("owner", None)
                it.pop("claimed_at", None)
        save_queue(q)

    push_change(f"러너: {exam_id} 진행 상태 저장·맡기 풂", apply)
