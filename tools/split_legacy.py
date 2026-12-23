"""2015 → 2022 대응표(legacy-map.md, 약 29KB)를 2015 과목별 발췌로 쪼갠다 — 분류·오르빗이 매번 전체를 읽지 않게.

사용: python3 tools/split_legacy.py [--out analysis-team/reference/legacy-excerpts]
→ <out>/<2015 과목>.md : 머리(출처 제외)의 '쓰는 법' + 그 과목 절 + 끝의 '요약' 절.
과목 이름: 수학(상), 수학(하), 수학Ⅰ, 수학Ⅱ, 확률과 통계, 미적분, 기하.
시험지 → 읽을 발췌 (2015 개정 시험)
- 고1 시험: 수학(상)·수학(하)          - 고2 시험: 수학Ⅰ·수학Ⅱ (+ 3월은 수학(상)·(하))
- 가형: 수학Ⅰ·미적분·확률과 통계       - 나형: 수학Ⅰ·수학Ⅱ·확률과 통계
- 2022학년도~ 고3 공통 1–22: 수학Ⅰ·수학Ⅱ, 선택 23–30: 그 과목 하나
legacy-map.md 를 고친 뒤 다시 돌린다.
"""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "analysis-team/reference/legacy-excerpts"))
    a = ap.parse_args()
    src = (ROOT / "analysis-team/reference/legacy-map.md").read_text(encoding="utf-8").splitlines(keepends=True)
    heads = [i for i, l in enumerate(src) if l.startswith("## ")]
    spans = {src[h][3:].strip(): (h, nxt) for h, nxt in zip(heads, heads[1:] + [len(src)])}
    use = next((s for t, s in spans.items() if t.startswith("쓰는 법")), None)
    summ = next((s for t, s in spans.items() if t.startswith("요약")), None)
    intro = src[0] + "\n" + ("".join(src[slice(*use)]) if use else "")
    tail = "".join(src[slice(*summ)]) if summ else ""
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for t, (h, nxt) in spans.items():
        if t.startswith(("출처", "쓰는 법", "요약")):
            continue
        name = re.split(r"\s+[—(→]", t)[0].strip()
        (out / f"{name}.md").write_text(intro + "".join(src[h:nxt]) + "\n" + tail, encoding="utf-8")
        print(f"{name}.md", nxt - h, "줄")


if __name__ == "__main__":
    main()
