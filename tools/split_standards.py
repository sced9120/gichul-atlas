"""성취기준 기준 자료를 과목별 발췌본으로 쪼갠다 (분류·오르빗이 매번 전체를 읽지 않게).

사용: python3 tools/split_standards.py   → analysis-team/reference/excerpts/<과목>.md
앞부분(검증 수준·코드 표기 규칙)과 그 과목 절만 담는다. standards-2022-math.md 를 고친 뒤 다시 돌린다.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / "analysis-team/reference/standards-2022-math.md").read_text(encoding="utf-8").splitlines(keepends=True)
heads = [i for i, l in enumerate(src) if l.startswith("## ")]
first = next(i for i in heads if not src[i].startswith(("## 출처", "## 남은 일")))
start = next(i for i, l in enumerate(src) if l.startswith("### 과목별 검증 수준"))
intro = "# 2022 개정 수학 성취기준 (과목 발췌)\n\n" + "".join(src[start:first])
out = ROOT / "analysis-team/reference/excerpts"
out.mkdir(exist_ok=True)
for a, b in zip(heads, heads[1:] + [len(src)]):
    title = re.sub(r"\s*\(.*|\s+—.*", "", src[a][3:]).strip()
    if title in ("남은 일", "출처"):
        continue
    (out / f"{title}.md").write_text(intro + "\n" + "".join(src[a:b]), encoding="utf-8")
    print(title, b - a, "줄")
