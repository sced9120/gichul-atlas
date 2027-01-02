"""밑그림의 빈 정답·배점 채우기 — prefill_batch.py / prefill_scan.py 다음에 돌린다 (AI 토큰 없음, haiku 정답·출처 호출을 대신함).

사용: python3 tools/fill_nulls.py <큐 id> [--work 폴더] [--subject-order 확률과통계,미적분,기하]
빈 칸(null)만 채우고 이미 있는 값은 바꾸지 않는다. 채운 값은 한 줄로 출력 → 오르빗이 직접 풀어 확인(검수는 그대로).

preprocess.py 가 놓치는 형식 (2026-12-23 남은 큐 점검으로 찾음)
- 정답 동그라미가 다음 번호에 붙음 '01. ⑤02. ②'                          (kice-2021-06-ga/na)
- 동그라미가 한자 자리 글자로 들어 있음 檾檿櫀櫁櫂 = ①~⑤                 (edu-2021-11-g1/g2)
- 번호 줄과 정답 줄이 따로 나옴 '01. 02. 03. ② ⑤ ⑤ … 16. 3 17. 4'        (kice-2022-11-*, kice-2021-12-na)
  → 번호를 차례로 쌓고, 동그라미는 가장 앞의 선택형 번호에, 숫자는 가장 앞의 단답형 번호에 준다.
- 배점이 수식 글꼴 숫자 '[2점]'(사용자 영역 코드) 또는 '점 [2 ]' 순서                  (edu-2020-09-g1/g2, edu-2020-10-g3-*, edu-2021-09-g1)
- 해설지 과목 제목이 깨진 글꼴이라 선택과목 구간을 못 찾음 → 23. 24. 25. 표가 나온 순서를 --subject-order 로 정함
  (평가원 해설 기본 순서: 확률과 통계, 미적분, 기하 — kice-2022-11 은 미적분 30번 143 으로 확인)
"""
import argparse
import json
import re
import sys
from pathlib import Path

import pymupdf as fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hwpeq  # noqa: E402
import preprocess  # noqa: E402
from prefill_batch import load_entry  # noqa: E402

CJK = {"檾": "①", "檿": "②", "櫀": "③", "櫁": "④", "櫂": "⑤"}
CIRC = preprocess.CIRCLED


def norm(text: str) -> str:
    t = preprocess.decode_hwpeq(text).translate(str.maketrans(CJK))
    t = re.sub(r"([①-⑤⓵-⓹➀-➄])", r" \1 ", t)          # '⑤02.' → ' ⑤ 02.'
    t = re.sub(r"(?<![\d.])(\d{1,2}\.)(?=[^\s\d]|\d+\.?\s)", r"\1 ", t)  # 날짜 '22.03.07' 은 그대로      # '25.15' → '25. 15'
    return t


def unglue(t: str, want: range) -> str:
    """'22. 2423. 2124.' → '22. 24 23. 21 24.' (단답 정답이 다음 번호에 붙어 나옴, kice-2021-06)."""
    for k in want:
        nxt = f"{k + 1:02d}"  # 다음 번호는 두 자리 그대로 찾는다 ('1025.' 를 '1'+'025.' 로 끊지 않게)
        t = re.sub(rf"(?<!\d)(0?{k}\.)\s*(\d{{1,3}}?)({nxt}\.)", r"\1 \2 \3", t)
    return t


def queue_parse(text: str, want: range, types: dict) -> dict:
    """'01. 02. ② ⑤' 처럼 번호와 정답이 따로 나오는 표."""
    ans, pend = {}, []
    for tok in text.split():
        m = re.fullmatch(r"0?(\d{1,2})\.", tok)
        if m and int(m.group(1)) in want and int(m.group(1)) not in ans and int(m.group(1)) not in pend:
            pend.append(int(m.group(1)))
        elif tok in CIRC:
            k = next((n for n in pend if types.get(n) != "단답형"), None)
            if k is not None:
                ans[k] = CIRC[tok]; pend.remove(k)
        elif re.fullmatch(r"\d{1,3}", tok) and pend:
            k = next((n for n in pend if types.get(n) == "단답형"), None)
            if k is not None:
                ans[k] = int(tok); pend.remove(k)
        if len(ans) == len(want):
            break
    return ans


def key_answers(path: str, want: range, subject: str | None, types: dict, order: list) -> dict:
    full = norm("\n".join(p.get_text() for p in fitz.open(path)))
    if want.start > 1:
        heads = list(preprocess.SECTION.finditer(full))
        if heads:
            full = preprocess.key_section(full, want, subject)
        else:  # 제목이 깨짐: '23. 24.' 가 붙어 나오는 표들을 순서대로 과목에 대응
            tabs = [m.start() for m in re.finditer(r"23\.\s+24\.", full)]
            sub = (subject or "").replace(" ", "")
            if sub in order and len(tabs) >= len(order):
                i = order.index(sub)
                full = full[tabs[i]: tabs[i + 1] if i + 1 < len(tabs) else len(full)]
    # 점 찍힌 표('01. ② 02.' 또는 '01. 02.')의 시작 — 머리말 날짜 '22.03.07'·해설 본문 '1. 출제의도' 는 건너뜀
    first = re.search(rf"(?<![\d.])0?{want.start}\.\s+(?:\S+\s+){{0,2}}0?{want.start + 1}\.", full)
    head = unglue(full[first.start() if first else 0:][:4000], want)
    if re.search(r"\d\.\s+0?\d{1,2}\.\s+0?\d{1,2}\.", head):  # 번호가 줄줄이 먼저 나오는 표
        a = queue_parse(head, want, types)
    else:
        a = preprocess.parse_answers(head, want)
    return {k: v for k, v in a.items() if not (types.get(k) == "선택형" and not 1 <= v <= 5)}


def std_type(no: int, e: dict) -> str:
    """번호로 정해지는 유형. 2015 가·나형·고1·고2(30문항): 1–21 선택, 22–30 단답 / 2022학년도~ 고3: 1–15·23–28 선택."""
    split = (e.get("range") or [1, 30])[1] <= 22 or (e.get("range") or [1])[0] >= 23 or e["grade"] == "고3" and e.get("subject") not in ("가형", "나형", "A형", "B형")
    if split:
        return "선택형" if no <= 15 or 23 <= no <= 28 else "단답형"
    return "선택형" if no <= 21 else "단답형"


def points_from(text: str):
    t = hwpeq.decode(text)
    m = re.findall(r"\[\s*(\d)\s*점\s*\]", t) or re.findall(r"점\s*\[\s*(\d)\s*\]", t)
    return int(m[-1]) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("id")
    ap.add_argument("--work")
    ap.add_argument("--subject-order", default="확률과통계,미적분,기하")
    ap.add_argument("--prefer-key", action="store_true", help="충돌하면 이 스크립트가 읽은 해설지 값으로 바꾼다 (해설지 쪽 그림으로 확인한 뒤에만)")
    a = ap.parse_args()
    e = load_entry(a.id)
    lo, hi = e.get("range") or [1, e["count"]]
    want = range(lo, hi + 1)
    work = Path(a.work) if a.work else ROOT / "analysis-team/work" / a.id
    batches = sorted(work.glob("batch-*.json"))
    items = {it["id"]: (b, it) for b in batches for it in json.loads(b.read_text(encoding="utf-8"))}
    pre = json.loads((work / "pre/pre.json").read_text(encoding="utf-8"))
    types = {}
    for pid, (_, it) in items.items():
        no = int(pid.rsplit("-q", 1)[1])
        types[no] = std_type(no, e)
        if it.get("type") != types[no]:  # 스캔 OCR 유형·글자 층 유형이 번호 규칙과 다르면 규칙을 따르고 알린다
            print(f"유형 q{no}: {it.get('type')} → {types[no]} (번호 규칙, 그림으로 확인)")
            it["type"] = types[no]
    doc = None if pre.get("scan") else fitz.open(ROOT / e["pdf"])
    ans = key_answers(str(ROOT / e["answer_key"]), want, e.get("subject"), types, a.subject_order.split(",")) if e.get("answer_key") else {}
    filled, still, conflict = [], [], []
    by_batch = {}
    for pid, (b, it) in items.items():
        no = int(pid.rsplit("-q", 1)[1])
        if it.get("answer") is None and no in ans:
            it["answer"] = ans[no]; filled.append(f"q{no}={ans[no]}")
        elif no in ans and it.get("answer") != ans[no]:
            conflict.append(f"q{no}: 밑그림 {it['answer']} / 해설지 {ans[no]}")
            if a.prefer_key:
                it["answer"] = ans[no]
        if it.get("points") is None and doc is not None:
            p = next((p for p in pre["problems"] if p["no"] == no), None)
            if p:
                x0, y0, x1, y1 = p["box"]
                pg = doc[p["page"] - 1]; r = pg.rect
                pts = points_from(pg.get_text("text", clip=fitz.Rect(x0 * r.width, y0 * r.height, x1 * r.width, y1 * r.height)))
                if pts:
                    it["points"] = pts; filled.append(f"q{no}:{pts}점")
        if it.get("answer") is None or it.get("points") is None:
            still.append(f"q{no}")
        by_batch.setdefault(b, []).append(it)
    for b, its in by_batch.items():
        b.write_text(json.dumps(its, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"채움 {len(filled)}: {' '.join(filled) or '없음'}")
    if conflict:
        print("충돌(해설지 쪽 그림으로 확인 후 --prefer-key 또는 손으로): " + " · ".join(conflict))
    print(f"남은 빈 칸: {' '.join(still) or '없음'}" + (" → 정답·출처(haiku) 또는 전사가 그림으로" if still else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
