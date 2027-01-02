"""EBSi 기출 자동 받기 (GitHub Actions 가 매주 실행 — .github/workflows/download-ebsi.yml).

한 번 실행에서 하는 일
1. 올해 시험(고1·고2·고3)을 받는다 → 새로 나온 시험지를 놓치지 않게.
2. `analysis-team/ebsi-backfill.json` 의 `pending` 맨 앞 묶음 하나를 받는다 → 지난 시험을 한 묶음씩 거슬러 채움.
   (선생님 결정 2026-11-28: 이미 받은 고1·고2 2024–2026 다음부터, 고3 2024–2026 먼저, 그 뒤 한 해씩 거슬러)
3. 받은 파일을 inbox 이름 규칙으로 바꿔 `inbox/` 에 넣는다. 이미 있는 이름은 건너뛴다.
   시험지 `YYMMGG.pdf`, 해설지 `YYMMGG-1.pdf`, 선택과목·가나형이 나뉜 시험은 `YYMMGG_미적분.pdf`, `YYMMGG_미적분-1.pdf`.
4. 받기가 모두 성공했을 때만 그 묶음을 `pending` 에서 `done` 으로 옮긴다.

  python3 tools/ebsi_auto.py --dry-run     # 목록만 보고 아무것도 바꾸지 않음
  python3 tools/ebsi_auto.py               # 받기 + inbox 넣기 + 진행 기록 갱신
쿠키는 환경 변수 EBSI_COOKIE 로 받는다 (download_ebsi.py 가 읽음).
"""

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
STATE = ROOT / "analysis-team" / "ebsi-backfill.json"
DOWNLOADER = ROOT / "tools" / "download_ebsi.py"
GRADE_CODE = {"고1": "01", "고2": "02", "고3": "03"}
# 제목에서 찾는 선택과목·유형 (긴 것부터)
SUBJECTS = [("가형-이산수학", "가형이산"), ("가형-확률과통계", "가형확통"), ("수학A", "A형"), ("수학B", "B형"),
            ("확률과 통계", "확률과통계"), ("확률과통계", "확률과통계"), ("미적분", "미적분"),
            ("기하", "기하"), ("가형", "가형"), ("나형", "나형")]


def safe(s: str) -> str:  # download_ebsi.py 의 safe() 와 같아야 한다 (받은 파일 이름을 다시 찾으므로)
    return re.sub(r'[\\/:*?"<>|]+', "", s).strip()


def exam_month(it: dict) -> tuple[int, int] | None:
    """(시행 연도, 월). 파일 경로의 날짜(YYYYMMDD)를 먼저 믿고, 없으면 제목에서 찾는다."""
    d = it.get("date") or ""
    if re.fullmatch(r"\d{8}", d):
        return int(d[:4]), int(d[4:6])
    t = it.get("title", "")
    m = re.search(r"(\d{4})년\s*(\d{1,2})월", t)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d{4})학년도", t)  # 평가원: 학년도 = 시행 연도 + 1
    if m:
        y = int(m.group(1)) - 1
        if "수능" in t or "수학능력시험" in t:
            return y, 11
        m2 = re.search(r"(\d{1,2})월", t)
        if m2:
            return y, int(m2.group(1))
    m = re.search(r"(\d{1,2})월", t)  # "고3 9월 모평(평가원) 미적분" 처럼 연도가 없으면 EBSi 목록의 연도 칸
    if m and re.fullmatch(r"\d{4}", str(it.get("year", ""))):
        return int(it["year"]), int(m.group(1))
    return None


def subject_tag(title: str) -> str:
    for word, tag in SUBJECTS:
        if word in title:
            return tag
    return ""


def inbox_name(it: dict) -> str | None:
    ym = exam_month(it)
    g = GRADE_CODE.get(it.get("grade", ""))
    if not ym or not g:
        return None
    y, m = ym
    tag = subject_tag(it.get("title", ""))
    if "예비" in it.get("title", ""):  # 수능 예비시행은 같은 달 학평과 이름이 겹치지 않게
        tag = f"{tag}예비"
    return f"{y % 100:02d}{m:02d}{g}" + (f"_{tag}" if tag else "")


def already(base: str) -> tuple[bool, bool]:
    """inbox 에 그 시험의 시험지·해설지가 이미 있는지 (해설지는 -1, --1, ---1 모두 인정)."""
    paper = (INBOX / f"{base}.pdf").exists()
    expl = any(re.fullmatch(rf"{re.escape(base)}-+1\.pdf", p.name) for p in INBOX.glob(f"{base}-*1.pdf"))
    return paper, expl


def download(job: dict, out: Path, dry: bool) -> int:
    cmd = [sys.executable, str(DOWNLOADER), "--from", str(job["from"]), "--to", str(job["to"]),
           "--grades", *job["grades"], "--out", str(out), "--explanations"]
    if dry:
        cmd.append("--dry-run")
    print("$", " ".join(cmd[1:]), flush=True)
    return subprocess.call(cmd)


def place(out: Path, dry: bool) -> dict:
    """받은 파일을 inbox 이름으로 옮긴다. 결과 집계를 돌려준다."""
    res = {"새 시험지": [], "새 해설지": [], "이미 있음": 0, "이름 못 정함": [], "이름 겹침": []}
    manifest = out / "목록.json"
    if not manifest.exists():
        return res
    used = set()
    for it in json.loads(manifest.read_text(encoding="utf-8")):
        if "짝수형" in it.get("title", ""):  # 수능 짝수형은 홀수형과 문항이 같고 순서만 다름 → 홀수형만 받는다
            continue
        base = inbox_name(it)
        if not base:
            res["이름 못 정함"].append(it.get("title", "?"))
            continue
        if base in used:
            res["이름 겹침"].append(f"{base} ← {it.get('title', '?')}")
            continue
        used.add(base)
        stem = f"{it['date'] or it['year']}_{safe(it['title'])}"
        folder = out / it["grade"] / it["year"]
        has_paper, has_expl = already(base)
        for kind, src, dest, have in (("새 시험지", folder / f"{stem}_문제.pdf", INBOX / f"{base}.pdf", has_paper),
                                      ("새 해설지", folder / f"{stem}_해설.pdf", INBOX / f"{base}-1.pdf", has_expl)):
            if have:
                res["이미 있음"] += 1
            elif src.exists():
                if not dry:
                    shutil.copyfile(src, dest)
                res[kind].append(dest.name)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="목록만 보고 파일·기록을 바꾸지 않음")
    ap.add_argument("--no-backfill", action="store_true", help="올해 시험만 받음")
    a = ap.parse_args()

    state = json.loads(STATE.read_text(encoding="utf-8"))
    this_year = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).year
    jobs = [{"grades": ["고1", "고2", "고3"], "from": this_year, "to": this_year, "label": f"올해({this_year})"}]
    backfill = None if a.no_backfill or not state["pending"] else state["pending"][0]
    if backfill:
        jobs.append({**backfill, "label": f"거슬러 채우기 {backfill['grades']} {backfill['from']}–{backfill['to']}"})

    fails = 0
    lines = [f"## EBSi 자동 받기 {'(목록만)' if a.dry_run else ''}"]
    with tempfile.TemporaryDirectory() as tmp:
        for k, job in enumerate(jobs):
            out = Path(tmp) / f"job{k}"
            code = download(job, out, a.dry_run)
            res = place(out, a.dry_run) if not a.dry_run else None
            ok = code == 0
            fails += not ok
            lines.append(f"- {job['label']}: {'성공' if ok else '실패(쿠키 만료일 수 있음 — 비밀 값 EBSI_COOKIE 갱신)'}")
            if res:
                lines.append(f"  - 새 시험지 {len(res['새 시험지'])} · 새 해설지 {len(res['새 해설지'])} · 이미 있음 {res['이미 있음']}")
                for key in ("새 시험지", "새 해설지", "이름 못 정함", "이름 겹침"):
                    if res[key]:
                        lines.append(f"  - {key}: " + ", ".join(res[key]))
            if job is not jobs[0] and ok and not a.dry_run:
                state["pending"].pop(0)
                state["done"].append({k2: job[k2] for k2 in ("grades", "from", "to")} | {"at": dt.date.today().isoformat()})

    if not a.dry_run:
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    report = "\n".join(lines)
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report + "\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
