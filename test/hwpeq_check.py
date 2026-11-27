"""수식 글꼴 해독(tools/hwpeq.py) 검증 — 검수된 문항의 LaTeX 와 PDF 글자 층의 글자 주머니가 얼마나 맞는지.

  python3 test/hwpeq_check.py [--show 10]
그림이 없는 문항은 거의 100% 맞아야 한다. 그림 문항은 그림 속 글자(O, x, y, 눈금 숫자)만큼 원본 쪽이 많다.
"""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hwpeq  # noqa: E402
import preprocess  # noqa: E402


def pdf_side(p: dict) -> str:
    t = re.sub(r"^\s*\d{1,2}\s*\.", "", p["text"])           # 문항 번호
    t = re.sub(r"\[\s*\d\s*점\s*\]", "", t)                    # 배점
    t = t.replace("이 문제지에 관한 저작권은 한국교육과정평가원에 있습니다.", "")
    t = re.sub(r"\(\s*단\s*,", "(단,", t)
    return t


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=8, help="가장 안 맞는 문항 몇 개를 보여 줄지")
    a = ap.parse_args()
    q = json.loads((ROOT / "analysis-team/queue.json").read_text(encoding="utf-8"))
    items = q["items"] if isinstance(q, dict) else q
    by_id = {p["id"]: p for p in json.loads((ROOT / "data/math/problems.src.json").read_text(encoding="utf-8"))}
    rows, pdf_texts = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for it in items:
            if it["status"] != "done":
                continue
            r = preprocess.run(str(ROOT / it["pdf"]), Path(tmp) / it["id"], None, 1, it.get("count", 30), 20)
            for p in r["problems"]:
                ref = by_id.get(f"{it['id']}-q{p['no']}")
                if not ref:
                    continue
                tr = ref["stem"] + " " + " ".join(ref.get("choices") or [])
                pdf_texts[ref["id"]] = pdf_side(p)
                c = hwpeq.compare(pdf_texts[ref["id"]], tr)
                rows.append((c["match"], bool(ref.get("figure")), ref["id"], c))
    for fig in (False, True):
        ms = sorted(m for m, f, *_ in rows if f == fig)
        if ms:
            ge = lambda x: sum(m >= x for m in ms) / len(ms)
            print(f"{'그림 문항' if fig else '그림 없는 문항'} {len(ms)}개: 중앙값 {ms[len(ms)//2]:.3f} · 0.98 이상 {ge(0.98):.0%} · 0.95 이상 {ge(0.95):.0%} · 0.90 이상 {ge(0.9):.0%}")
    # 일부러 숫자 하나를 바꿔 옮겨 적기 실수를 흉내 냈을 때 잡아내는 비율
    import random
    rnd, caught, tried = random.Random(7), 0, 0
    for m, fig, pid, c in rows:
        ref = by_id[pid]
        digits = [i for i, ch in enumerate(ref["stem"]) if ch.isdigit()]
        if fig or m < 0.98 or not digits:
            continue
        i = rnd.choice(digits)
        wrong = ref["stem"][:i] + str((int(ref["stem"][i]) + rnd.randint(1, 9)) % 10) + ref["stem"][i + 1:]
        tr = wrong + " " + " ".join(ref.get("choices") or [])
        tried += 1
        caught += bool(hwpeq.compare(pdf_texts[pid], tr)["missing"])
    print(f"숫자 하나 틀린 전사 {tried}개 중 {caught}개({caught / max(tried, 1):.0%})를 '원본에만 있는 글자'로 잡아냄")

    print("\n가장 안 맞는 그림 없는 문항:")
    for m, f, pid, c in sorted(r for r in rows if not r[1])[: a.show]:
        print(f"  {pid} {m:.3f}  원본에만: {c['missing'][:60]!r}  전사에만: {c['extra'][:60]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
