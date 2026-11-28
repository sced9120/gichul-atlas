"""기출 분석 하네스 — 러너(tools/runner.py)를 어느 컴퓨터에서든 같은 방식으로 설치·점검·실행·예약한다.

파이썬 표준 라이브러리만 쓴다 (설치 전에도 돌아야 하므로). 맥·윈도우·리눅스 모두.

  python3 tools/harness.py setup            # .venv 만들기, 파이썬·노드 패키지 설치, 도구 경로 기록
  python3 tools/harness.py doctor           # 돌리는 데 필요한 것이 다 있는지 (Claude 로그인·Gemini·git push 포함)
  python3 tools/harness.py run [러너 옵션]  # 잠금 → git pull → 접수 → 러너 실행 → 기록 (예약 작업이 부르는 명령)
  python3 tools/harness.py schedule [--time 00:07] [--remove] [--dry-run]   # 매일 밤 예약 등록/해제

이 컴퓨터만의 설정은 저장소에 올리지 않는 두 파일에 둔다 (.gitignore):
  harness.local.json  — setup 이 기록하는 도구 경로 (claude, node, npm, git). 예약 작업은 셸 설정을 읽지 않아서 필요하다.
  .env.local          — 비밀 값·이 컴퓨터 설정. 선생님이 직접 만든다. 예: GEMINI_API_KEY=… (없으면 Claude 만 씀), RUNNER_HOST=집-맥북,
                        RUNNER_ARGS="--order newest --grade 고3" (예약 실행의 러너 옵션)

컴퓨터 여러 대에서 돌려도 된다 — 시험지 맡기·최신 위 반영·멈출 때 저장 (tools/gitsync.py, docs/runner.md).
"""

import argparse
import datetime as dt
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
LOCAL = ROOT / "harness.local.json"
ENVF = ROOT / ".env.local"
LOCK = ROOT / "analysis-team/.runner.lock"
LOGDIR = ROOT / "analysis-team/log/local"
LABEL = "uk.hsorbit.gichul-runner"
TASK = "GichulAtlasRunner"
OS = os.environ.get("HARNESS_OS") or platform.system()  # HARNESS_OS 는 시험용 (다른 OS 의 예약 내용을 --dry-run 으로 보기)
WIN = OS == "Windows"
MAC = OS == "Darwin"
KST = dt.timezone(dt.timedelta(hours=9))
LOCK_STALE_H = 3


def vpy() -> Path:
    return VENV / ("Scripts/python.exe" if WIN else "bin/python")


def sh(cmd, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, **kw)


def local() -> dict:
    return json.loads(LOCAL.read_text(encoding="utf-8")) if LOCAL.exists() else {}


def env() -> dict:
    """예약 작업에서도 같은 환경: 기록된 도구 경로 + .venv 를 PATH 앞에, .env.local 값 읽기."""
    e = dict(os.environ)
    dirs = [str(vpy().parent)] + [str(Path(p).parent) for p in local().get("tools", {}).values() if p]
    e["PATH"] = os.pathsep.join(dict.fromkeys(dirs + e.get("PATH", "").split(os.pathsep)))
    if ENVF.exists():
        for line in ENVF.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                e[k.strip()] = v.strip().strip('"').strip("'")
    e["PYTHONUTF8"] = "1"
    return e


# ═════════════════════════ setup ═════════════════════════

def setup(_a) -> int:
    print("1) 가상 환경 .venv")
    if not vpy().exists():
        r = sh([sys.executable, "-m", "venv", str(VENV)])
        if r.returncode:
            print("   만들지 못함:", r.stderr.strip()[-300:])
            return 1
    if WIN:  # npm 스크립트가 'python3' 를 부르므로 윈도우 .venv 에도 python3.exe 를 둔다
        p3 = vpy().with_name("python3.exe")
        if not p3.exists():
            shutil.copyfile(vpy(), p3)
    print("2) 파이썬 패키지 (requirements.txt)")
    r = sh([str(vpy()), "-m", "pip", "install", "-q", "-r", "requirements.txt"])
    print("   " + ("완료" if r.returncode == 0 else "실패: " + r.stderr.strip()[-300:]))
    print("3) 노드 패키지 (npm ci)")
    npm = shutil.which("npm")
    if npm:
        r = sh([npm, "ci", "--silent"], shell=WIN)
        print("   " + ("완료" if r.returncode == 0 else "실패: " + (r.stderr or r.stdout).strip()[-300:]))
    else:
        print("   npm 없음 — Node.js(LTS)를 설치한 뒤 다시 setup")
    tools = {t: shutil.which(t) for t in ("claude", "node", "npm", "git")}
    LOCAL.write_text(json.dumps({"tools": tools, "at": dt.datetime.now(KST).isoformat(timespec="minutes"),
                                 "host": platform.node()}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("4) 도구 경로 기록 → harness.local.json")
    for t, p in tools.items():
        print(f"   {t:7} {p or '없음'}")
    print("\n다음: python3 tools/harness.py doctor")
    return 0


# ═════════════════════════ doctor ═════════════════════════

def doctor(a) -> int:
    e = env()
    rows = []

    def check(name, ok, fix=""):
        rows.append((ok, name, fix))

    check(f"파이썬 {platform.python_version()} (3.10 이상)", sys.version_info >= (3, 10), "python.org 에서 3.10 이상 설치")
    check(".venv", vpy().exists(), "python3 tools/harness.py setup")
    if vpy().exists():
        r = sh([str(vpy()), "-c", "import pymupdf, hwpx, PIL"], env=e)
        check("파이썬 패키지 (pymupdf·python-hwpx·pillow)", r.returncode == 0, "python3 tools/harness.py setup")
    node = shutil.which("node", path=e["PATH"])
    check("Node.js", bool(node), "nodejs.org 에서 LTS 설치 후 setup")
    check("노드 패키지 (node_modules)", (ROOT / "node_modules").exists(), "python3 tools/harness.py setup")
    git = shutil.which("git", path=e["PATH"])
    check("git", bool(git), "git 설치")
    if git:
        name = sh([git, "config", "user.name"]).stdout.strip()
        check(f"git 사용자 이름 ({name or '없음'})", bool(name), 'git config --global user.name "이름" / user.email "메일"')
        r = sh([git, "push", "--dry-run", "-q", "origin", "HEAD:main"], env=e, timeout=60)
        check("GitHub 에 push 가능", r.returncode == 0, "GitHub 로그인(gh auth login 또는 자격 증명) — " + r.stderr.strip()[-120:])
    claude = shutil.which("claude", path=e["PATH"])
    check("Claude Code (claude)", bool(claude), "npm i -g @anthropic-ai/claude-code 후 setup")
    if claude and not a.quick:
        try:
            r = sh([claude, "-p", "OK 라고만 답해", "--model", "haiku", "--output-format", "json", "--tools", ""],
                   env=e, timeout=120, shell=WIN)
            j = json.loads(r.stdout or "{}")
            ok = not j.get("is_error") and bool(j.get("result"))
            check("Claude 로그인 (claude -p 로 짧게 불러 봄)", ok,
                  "터미널에서 claude 를 한 번 실행해 로그인 — " + str(j.get("result") or r.stderr)[:120])
        except Exception as ex:  # noqa: BLE001
            check("Claude 로그인 (claude -p 로 짧게 불러 봄)", False, str(ex)[:120])
    key = e.get("GEMINI_API_KEY")
    if key:
        try:
            req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                         headers={"x-goog-api-key": key})
            with urllib.request.urlopen(req, timeout=20) as r:
                check("Gemini API 키", r.status == 200)
        except Exception as ex:  # noqa: BLE001
            check("Gemini API 키", False, f".env.local 의 GEMINI_API_KEY 확인 — {str(ex)[:80]}")
    else:
        rows.append((None, "Gemini API 키 (선택)", ".env.local 에 GEMINI_API_KEY=… — 없으면 Claude 만 씀"))
    check("러너 가상 시험 파일", (ROOT / "test/runner_replay.py").exists())
    sched = schedule_status()
    rows.append((None if sched is None else bool(sched), f"매일 밤 예약 ({sched or '없음'})", "python3 tools/harness.py schedule"))

    for ok, name, fix in rows:
        mark = "✅" if ok else ("➖" if ok is None else "❌")
        print(f"{mark} {name}" + (f"\n     → {fix}" if ok is False and fix else ""))
    bad = sum(1 for ok, *_ in rows if ok is False)
    print(f"\n{'준비 완료' if not bad else f'고칠 것 {bad}개'}")
    return 1 if bad else 0


# ═════════════════════════ run ═════════════════════════

def run(a, extra: list[str]) -> int:
    LOGDIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(KST)
    logp = LOGDIR / f"{stamp:%Y-%m-%d_%H%M}.log"
    if LOCK.exists():
        age = (time.time() - LOCK.stat().st_mtime) / 3600
        if age < LOCK_STALE_H:
            print(f"건너뜀: 다른 실행이 진행 중 ({LOCK.read_text(encoding='utf-8').strip()}, {age:.1f}시간 전)")
            return 0
    LOCK.write_text(f"{platform.node()} pid {os.getpid()} {stamp.isoformat(timespec='minutes')}", encoding="utf-8")
    e = env()
    py = str(vpy()) if vpy().exists() else sys.executable
    if not extra and e.get("RUNNER_ARGS"):  # 예약 실행의 러너 옵션 — .env.local 의 RUNNER_ARGS="--order newest --grade 고3"
        import shlex
        extra = shlex.split(e["RUNNER_ARGS"])
    steps = [
        ("최신 받기", ["git", "pull", "-q", "--rebase", "--autostash", "origin", "main"]),
        ("접수", [py, "tools/runner.py", "register"]),
        ("러너", [py, "tools/runner.py", "run", *extra]),
    ]
    code = 0
    try:
        with logp.open("w", encoding="utf-8") as log:
            log.write(f"# 하네스 실행 {stamp.isoformat(timespec='minutes')} · {platform.node()}\n")
            for name, cmd in steps:
                log.write(f"\n## {name}: {' '.join(cmd)}\n")
                log.flush()
                r = subprocess.run(cmd, cwd=ROOT, env=e, stdout=log, stderr=subprocess.STDOUT, text=True)
                if r.returncode:
                    log.write(f"\n!! {name} 실패 (종료 코드 {r.returncode})\n")
                    code = r.returncode
                    break
    finally:
        LOCK.unlink(missing_ok=True)
    print(logp.read_text(encoding="utf-8")[-1500:])
    print(f"\n기록: {logp.relative_to(ROOT)}")
    return code


# ═════════════════════════ schedule ═════════════════════════

def plist_path() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def schedule_status():
    if MAC:
        return "launchd " + plist_path().name if plist_path().exists() else None
    if WIN:
        if not shutil.which("schtasks"):
            return None
        r = subprocess.run(["schtasks", "/Query", "/TN", TASK], capture_output=True, text=True)
        return "작업 스케줄러 " + TASK if r.returncode == 0 else None
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True) if shutil.which("crontab") else None
    return "cron" if r and "harness.py run" in r.stdout else None


def schedule(a) -> int:
    hh, mm = (int(x) for x in a.time.split(":"))
    py = str(vpy() if vpy().exists() else Path(sys.executable))
    harness = str(ROOT / "tools/harness.py")
    if MAC:
        p = plist_path()
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key><array><string>{py}</string><string>{harness}</string><string>run</string></array>
  <key>WorkingDirectory</key><string>{ROOT}</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hh}</integer><key>Minute</key><integer>{mm}</integer></dict>
  <key>StandardOutPath</key><string>{LOGDIR}/launchd.out</string>
  <key>StandardErrorPath</key><string>{LOGDIR}/launchd.err</string>
</dict></plist>
"""
        uid = str(os.getuid()) if hasattr(os, "getuid") else "501"
        cmds = [["launchctl", "bootout", f"gui/{uid}", str(p)]]
        if not a.remove:
            cmds.append(["launchctl", "bootstrap", f"gui/{uid}", str(p)])
        if a.dry_run:
            print(f"{p}\n{body}" if not a.remove else f"지울 파일: {p}")
            print("\n".join(" ".join(c) for c in cmds))
            return 0
        subprocess.run(cmds[0], capture_output=True)  # 있던 것 내리기 (없으면 오류 무시)
        if a.remove:
            p.unlink(missing_ok=True)
            print("예약 해제")
            return 0
        LOGDIR.mkdir(parents=True, exist_ok=True)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
        r = subprocess.run(cmds[1], capture_output=True, text=True)
        print("예약 등록: 매일 %02d:%02d (launchd — 그 시각에 잠자기였으면 깨어날 때 실행)" % (hh, mm)
              if r.returncode == 0 else "등록 실패: " + r.stderr)
        return r.returncode
    if WIN:
        cmd = ["schtasks", "/Delete", "/TN", TASK, "/F"] if a.remove else \
            ["schtasks", "/Create", "/SC", "DAILY", "/ST", f"{hh:02d}:{mm:02d}", "/TN", TASK,
             "/TR", f'"{py}" "{harness}" run', "/F"]
        if a.dry_run:
            print(subprocess.list2cmdline(cmd))
            return 0
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(("예약 해제" if a.remove else "예약 등록: 매일 %02d:%02d (작업 스케줄러)" % (hh, mm))
              if r.returncode == 0 else "실패: " + (r.stderr or r.stdout))
        return r.returncode
    # 리눅스: cron
    if not shutil.which("crontab") and not a.dry_run:
        print("crontab 이 없음 — cron 을 설치하거나 systemd 타이머로 매일 `python3 tools/harness.py run` 을 돌린다")
        return 1
    line = f"{mm} {hh} * * * cd {ROOT} && {py} {harness} run >> {LOGDIR}/cron.out 2>&1"
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout if shutil.which("crontab") else ""
    keep = [l for l in cur.splitlines() if "harness.py run" not in l]
    new = "\n".join(keep + ([] if a.remove else [line])) + "\n"
    if a.dry_run:
        print(new)
        return 0
    r = subprocess.run(["crontab", "-"], input=new, text=True, capture_output=True)
    print(("예약 해제" if a.remove else f"예약 등록: {line}") if r.returncode == 0 else "실패: " + r.stderr)
    return r.returncode


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    d = sub.add_parser("doctor")
    d.add_argument("--quick", action="store_true", help="Claude 를 실제로 불러 보지 않음")
    sub.add_parser("run", help="나머지 옵션은 runner.py run 에 그대로 넘김 (예: --exams 2 --minutes 60)")
    s = sub.add_parser("schedule")
    s.add_argument("--time", default="00:07", help="매일 실행 시각 (이 컴퓨터 시간, 기본 00:07)")
    s.add_argument("--remove", action="store_true")
    s.add_argument("--dry-run", action="store_true", help="무엇을 등록할지 보여 주기만")
    a, extra = ap.parse_known_args()
    if a.cmd == "run":
        return run(a, extra)
    if extra:
        ap.error(f"모르는 옵션: {extra}")
    return {"setup": setup, "doctor": doctor, "schedule": schedule}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
