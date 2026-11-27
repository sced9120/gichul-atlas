"""전처리(tools/preprocess.py) 결과를 이미 오르빗 검수를 통과한 문항과 맞춰 본다.

  python3 test/preprocess_check.py            # 끝난 시험지 전부
  python3 test/preprocess_check.py edu-2025-06-g1
배점·정답·선택형/단답형이 검수된 값과 다르면 목록으로 보여 준다. 틀린 값이 0개여야 통과 (못 뽑은 빈 칸은 따로 셈).
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import preprocess  # noqa: E402


def main() -> int:
    q = json.loads((ROOT / "analysis-team/queue.json").read_text(encoding="utf-8"))
    items = q["items"] if isinstance(q, dict) else q
    only = set(sys.argv[1:])
    src = json.loads((ROOT / "data/math/problems.src.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in src}
    total = bad = 0
    blanks = {}
    with tempfile.TemporaryDirectory() as tmp:
        for it in items:
            if it["status"] != "done" or (only and it["id"] not in only):
                continue
            lo, hi = it.get("range") or [1, it.get("count", 30)]
            r = preprocess.run(str(ROOT / it["pdf"]), Path(tmp) / it["id"],
                               str(ROOT / it["answer_key"]) if it.get("answer_key") else None, lo, hi, 50)
            diffs = []
            if r["missing"]:
                diffs.append(f"못 찾은 번호 {r['missing']}")
            for p in r["problems"]:
                ref = by_id.get(f"{it['id']}-q{p['no']}")
                if not ref:
                    continue
                total += 1
                for k in ("points", "answer", "type"):
                    if p[k] is None:
                        blanks[k] = blanks.get(k, 0) + 1  # 못 뽑은 칸 — 뒤 칸(독립 풀이)이 채움, 틀린 값은 아님
                    elif p[k] != ref.get(k):
                        diffs.append(f"{p['no']}번 {k}: 전처리 {p[k]!r} / 검수 {ref.get(k)!r}")
            intents = sum(1 for p in r["problems"] if p["intent"])
            bad += len(diffs)
            print(f"{it['id']}: 문항 {len(r['problems'])} · 출제의도 {intents} · 다른 칸 {len(diffs)}")
            for d in diffs:
                print("   ", d)
    print(f"\n검수 문항 {total}개와 비교 · 틀린 값 {bad}개 · 빈 칸 {blanks or '없음'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
