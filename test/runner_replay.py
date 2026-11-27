"""러너(tools/runner.py) 가상 시험 — 저장소를 임시 폴더에 복사해, 검수된 시험지를 다시 'todo' 로 돌리고
가짜 실행기(replay)로 그래프 전체를 돌린다. 일부러 틀린 답을 섞어(--inject) 되돌림 화살표도 시험한다.

  python3 test/runner_replay.py [--inject 0.3]
통과: 반영 결과가 검수본(problems.src.json)과 모두 같음 (원래 선생님 확인 대상인 문항은 needs_teacher 로).
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inject", type=float, default=0.3)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        sb = Path(tmp) / "repo"
        shutil.copytree(ROOT, sb, ignore=shutil.ignore_patterns(".git", "node_modules", "work"))
        qp = sb / "analysis-team/queue.json"
        q = json.loads(qp.read_text(encoding="utf-8"))
        for it in q["items"]:
            it["status"] = "todo" if it["status"] == "done" else "skip"
        qp.write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(sb / "analysis-team/state", ignore_errors=True)
        r = subprocess.run([sys.executable, "tools/runner.py", "run", "--exec", "replay", "--inject", str(a.inject),
                            "--no-commit", "--exams", "999"], cwd=sb, capture_output=True, text=True)
        print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-800:])
        truth = {p["id"]: p for p in json.loads((ROOT / "data/math/problems.src.json").read_text(encoding="utf-8"))}
        got = {p["id"]: p for p in json.loads((sb / "data/math/problems.src.json").read_text(encoding="utf-8"))}
        ig = ("figure", "figureWidthMm")  # 그림 조각은 가짜 위치로 다시 자르므로 비교에서 뺌
        diff = [i for i in truth if {k: v for k, v in truth[i].items() if k not in ig}
                != {k: v for k, v in got.get(i, {}).items() if k not in ig}]
        print(f"검수본 {len(truth)}문항 중 반영 결과가 다른 문항 {len(diff)}개", diff[:5])
        return 1 if diff or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
