"""전처리 칸 ②③ — 시험지·해설지 PDF 의 글자 층에서 AI 없이 뽑을 수 있는 것을 모두 뽑는다 (docs/graph-plan.md).

뽑는 것 (문항마다)
- 번호, 쪽, 문항 영역(쪽 비율 좌표), 배점 [n점], 선택형/단답형, 글자 층 글(한글 + 해독한 수식 글자, 수식 모양은 없음)
- 문항 하나만 자른 그림 (q01.png …) — 전사 팀원은 쪽 전체 대신 이것만 본다
- 해설지 정답표의 정답, 해설의 [출제의도] 문구 (분류 후보를 좁히는 힌트)

  python3 tools/preprocess.py <시험지.pdf> <출력폴더> [--key 해설지.pdf] [--range 23 30] [--subject 미적분] [--dpi 200]
출력: 출력폴더/pre.json, 출력폴더/qNN.png

못 뽑은 값은 null 로 둔다 (단답형 정답이 수식으로만 그려진 해설지 등) — 뒤 칸(독립 풀이)이 채운다.
"""

import argparse
import json
import re
import sys
from pathlib import Path

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hwpeq  # noqa: E402

# 한글 수식 글꼴(HyhwpEQ)은 숫자를 사용자 영역 코드로 넣는다: U+E034~E03C = 1~9, U+E03D = 0
# (2026-11-28, 검수된 단답형 정답과 맞춰 확인). 해설지 정답표의 단답형 정답이 이 코드로 들어 있다.
HWPEQ_DIGITS = {chr(0xE033 + d): str(d) for d in range(1, 10)} | {chr(0xE03D): "0"}


def decode_hwpeq(text: str) -> str:
    return text.translate(str.maketrans(HWPEQ_DIGITS))


CIRCLED = {"①": 1, "②": 2, "③": 3, "④": 4, "⑤": 5, "⓵": 1, "⓶": 2, "⓷": 3, "⓸": 4, "⓹": 5,
           "➀": 1, "➁": 2, "➂": 3, "➃": 4, "➄": 5}  # 평가원 해설은 ⓵~⓹, 가끔 ➀~➄
START = re.compile(r"^\s*(\d{1,2})\s*\.(\s|$)")  # 문항 시작 줄: "12. 함수 …" (번호만 따로 있는 "3." 줄 포함)


# ───────────────────────── 시험지 ─────────────────────────

def page_lines(page):
    """쪽의 글자 줄 [(x0, y0, x1, y1, 글자)] — 위에서 아래로."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"])
            if t.strip():
                out.append((*l["bbox"], t))
    return sorted(out, key=lambda r: (r[1], r[0]))


def col_split(page) -> float:
    """오른쪽 단이 시작하는 x. 쪽 크기·여백이 시험지마다 달라 쪽 가운데가 아닌 '오른쪽 단 문항 번호의 왼쪽 끝'으로 잰다."""
    w = page.rect.width
    xs = [l[0] for l in page_lines(page) if START.match(l[4]) and l[0] > w * 0.3]
    return min(xs) - 3 if xs else w / 2


def find_starts(doc, want: range):
    """문항 시작 위치. 번호가 want 순서대로 나와야 인정한다 (본문 속 '2.' 같은 가짜 시작을 거름)."""
    starts, k = [], want.start
    for pn, page in enumerate(doc):
        mid = col_split(page)
        lines = page_lines(page)
        # 왼쪽 단 먼저, 그다음 오른쪽 단
        for col in (0, 1):
            col_lines = [l for l in lines if (l[0] < mid) == (col == 0)]
            margin = min((l[0] for l in col_lines), default=0)
            for x0, y0, x1, y1, t in col_lines:
                m = START.match(t)
                if m and int(m.group(1)) == k and x0 - margin < 15:
                    starts.append({"no": k, "page": pn, "col": col, "y": y0, "x": x0})
                    k += 1
                    if k == want.stop:
                        return starts
    return starts


def column_box(page, col):
    """그 쪽 그 단의 글자가 있는 범위 (머리말·쪽 번호·두 단에 걸친 제목 줄 제외). 단 경계는 쪽 가운데."""
    r, mid = page.rect, col_split(page)
    ls = [l for l in page_lines(page)
          if (l[0] < mid) == (col == 0) and not (l[0] < mid < l[2] - 10)
          and r.height * 0.06 < l[1] < r.height * 0.95 and not re.fullmatch(r"[\d\s]+|제\s*\d\s*교시", l[4].strip())]
    if not ls:
        return None
    x0 = min(l[0] for l in ls)
    x1 = mid - 2 if col == 0 else max(l[2] for l in ls)
    return x0, x1, max(l[3] for l in ls)


def lift_tops(doc, starts):
    """문항 윗경계를 번호 줄이 아니라 그 줄에 붙은 수식의 맨 위로 (분수 분자·지수가 번호 줄보다 위에 있음)."""
    for s in starts:
        page = doc[s["page"]]
        mid = col_split(page)
        near = [l[1] for l in page_lines(page) if (l[0] < mid) == (s["col"] == 0)
                and s["y"] - 20 <= l[1] < s["y"] and l[3] >= s["y"] - 12
                and any(0xE000 <= ord(c) <= 0xF8FF for c in l[4])]  # 수식 글꼴 줄만 (머리말·쪽 번호 제외)
        s["y"] = min([s["y"], *near])


def cut_problems(doc, starts):
    """문항 영역: 시작 줄부터 같은 단의 다음 문항 시작 전(또는 단 끝)까지."""
    lift_tops(doc, starts)
    probs = []
    for i, s in enumerate(starts):
        page = doc[s["page"]]
        box = column_box(page, s["col"])
        if box is None:
            continue
        cx0, cx1, cy1 = box
        nxt = starts[i + 1] if i + 1 < len(starts) else None
        same = nxt and nxt["page"] == s["page"] and nxt["col"] == s["col"]
        y1 = nxt["y"] - 4 if same else cy1 + 4
        # 시험지 끝 안내문('※ 확인 사항 …')은 문항이 아니다
        tail = [l[1] for l in page_lines(page) if "확인 사항" in l[4] and l[1] > s["y"] and cx0 - 10 <= l[0] <= cx1]
        if tail:
            y1 = min(y1, min(tail) - 4)
        rect = fitz.Rect(cx0 - 6, s["y"] - 6, cx1 + 6, y1)
        text = page.get_text("text", clip=rect)
        # 그림 흔적: 영역 안의 큰 선·도형(25pt 넘는 상자)이나 그림. 검수된 문항으로 재 보니 그림 문항 86% 를 잡고
        # 그림 없는 문항 494개 중 6개만 잘못 표시 (2026-11-28) — 전사에게 알려 주고 ⑤ 에서 빠뜨림을 잡는 데 쓴다
        big = any(((d["rect"] & rect).width > 25 and (d["rect"] & rect).height > 25)
                  for d in page.get_drawings() if d["rect"].intersects(rect))
        big = big or any(fitz.Rect(im["bbox"]).intersects(rect) and fitz.Rect(im["bbox"]).width > 25
                         for im in page.get_image_info())
        pts = re.findall(r"\[\s*(\d)\s*점\s*\]", text)
        r = page.rect
        probs.append({
            "no": s["no"],
            "page": s["page"] + 1,
            "box": [round((rect.x0 - r.x0) / r.width, 4), round((rect.y0 - r.y0) / r.height, 4),
                    round((rect.x1 - r.x0) / r.width, 4), round((rect.y1 - r.y0) / r.height, 4)],
            "points": int(pts[-1]) if pts else None,
            "type": "선택형" if sum(c in text for c in CIRCLED) >= 4 else "단답형",
            "text": " ".join(hwpeq.decode(text).split()),
            "figureHint": big,  # 수식 글자도 보통 글자로 (모양은 없음)
            "_rect": rect,
        })
    return probs


# ───────────────────────── 해설지 ─────────────────────────

def answer_like(t: str) -> bool:
    return t in CIRCLED or bool(re.fullmatch(r"\d{1,3}", t))


def parse_answers(text: str, want: range) -> dict:
    """정답표 → {번호: 정답}. 두 형식을 모두 읽는다.
    교육청: '1 ③ 2 ① … 22 20 23 6 …' (번호에 점 없음) / 평가원 해설: '01. ② 02. ⑤ … 16.  17.' (단답이 수식이면 비어 있음)"""
    toks = text.split()
    ans, k, i = {}, want.start, 0
    while i < len(toks) and k < want.stop:
        t = toks[i]
        m = re.fullmatch(r"0?(\d{1,2})(\.?)", t)
        if m and int(m.group(1)) == k:
            dotted = m.group(2) == "."
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            after = toks[i + 2] if i + 2 < len(toks) else ""
            if nxt in CIRCLED:
                ans[k] = CIRCLED[nxt]; i += 2; k += 1
            elif (re.fullmatch(r"\d{2,5}", nxt) and k + 1 in want and nxt.endswith(str(k + 1))
                  and len(nxt) > len(str(k + 1)) and answer_like(after)
                  and (i + 3 >= len(toks) or toks[i + 3] in (str(k + 2), f"{k + 2}."))):
                # '24 27025 7 26' — 정답 270 과 다음 번호 25 가 붙어 나온 경우
                ans[k] = int(nxt[: -len(str(k + 1))])
                toks[i + 1] = str(k + 1)
                i += 1; k += 1
            elif re.fullmatch(r"\d{1,3}", nxt):
                # 다음 번호 라벨인지 정답인지: '22 23 24' 처럼 바로 뒤가 그다음 번호이거나 정답일 수 없는 글자면 빈 칸
                if not dotted and nxt == str(k + 1) and k + 1 in want and (after == str(k + 2) or not answer_like(after)):
                    i += 1
                else:
                    ans[k] = int(nxt); i += 2
                k += 1
            elif dotted or k != want.start:
                i += 1; k += 1  # 정답 칸이 비어 있음 (수식으로만 그려짐)
            else:
                i += 1  # 머리말의 쪽 번호 '1' — 아직 정답표 시작 전
        else:
            i += 1
    return ans


SECTION = re.compile(r"\[\s*(?:선택\s*[:：]\s*)?(확률과\s*통계|미적분|기하)\s*\]")
INTENT = re.compile(r"(?m)^\s*(\d{1,2})\s*\.\s*\[?\s*출제\s*의도\s*\]?\s*[:：]?\s*")


def key_section(full: str, want: range, subject: str | None) -> str:
    """해설지에서 이 범위의 부분만. 선택과목(23~)은 '[미적분]'·'■ [선택: 미적분]' 제목 뒤부터 다음 과목 제목 전까지
    (한 해설지에 세 과목이 다 들어 있는 경우가 있다)."""
    if want.start == 1:
        return full
    heads = list(SECTION.finditer(full))
    if not heads:
        return full
    norm = lambda t: re.sub(r"\s", "", t)
    pick = next((h for h in heads if subject and norm(h.group(1)) == norm(subject)), heads[0])
    nxt = next((h.start() for h in heads if h.start() > pick.start()), len(full))
    return full[pick.end(): nxt]


def parse_key(path: str, want: range, subject: str | None = None) -> tuple[dict, dict]:
    doc = fitz.open(path)
    full = key_section(decode_hwpeq("\n".join(p.get_text() for p in doc)), want, subject)
    ms = [m for m in INTENT.finditer(full) if int(m.group(1)) in want]
    first = next((m for m in ms if int(m.group(1)) == want.start), None)
    table = full[: first.start()] if first else full[:3000]
    answers = parse_answers(table, want)

    intents = {}
    for m in ms:
        no = int(m.group(1))
        if no in intents:
            continue
        rest = full[m.end(): m.end() + 300]
        cut = re.search(r"정답\s*풀이", rest)
        body = rest[: cut.start()] if cut and cut.start() < 200 else rest.split("\n", 1)[0]
        intents[no] = " ".join(body.split())
    # 정답표에 빈 칸이 있으면 풀이 끝의 '정답 ②' / '정답 12' 로 채운다
    for i, m in enumerate(ms):
        no = int(m.group(1))
        if answers.get(no) is None:
            seg = full[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(full)]
            g = re.findall(r"정답\s*([①-⑤⓵-⓹➀-➄]|\d{1,3})(?!\d)", seg)
            if g:
                answers[no] = CIRCLED.get(g[-1]) or int(g[-1])
    return answers, intents


# ───────────────────────── 실행 ─────────────────────────

def run(pdf: str, out: Path, key: str | None, lo: int, hi: int, dpi: int, subject: str | None = None) -> dict:
    if subject is None:  # 파일 이름 YYMMGG_미적분.pdf 의 과목
        m = re.search(r"_([^_/\\-]+?)(?:-+\d)?\.pdf$", pdf)
        subject = {"확률과통계": "확률과 통계"}.get(m.group(1), m.group(1)) if m else None
    want = range(lo, hi + 1)
    doc = fitz.open(pdf)
    probs = cut_problems(doc, find_starts(doc, want))
    answers, intents = parse_key(key, want, subject) if key else ({}, {})
    out.mkdir(parents=True, exist_ok=True)
    for p in probs:
        page = doc[p["page"] - 1]
        img = f"q{p['no']:02d}.png"
        page.get_pixmap(dpi=dpi, clip=p.pop("_rect")).save(out / img)
        p["image"] = img
        p["answer"] = answers.get(p["no"])
        p["intent"] = intents.get(p["no"])
    found = {p["no"] for p in probs}
    res = {
        "pdf": pdf, "key": key, "range": [lo, hi],
        "missing": [n for n in want if n not in found],
        "noAnswer": [p["no"] for p in probs if p["answer"] is None],
        "noPoints": [p["no"] for p in probs if p["points"] is None],
        "problems": probs,
    }
    (out / "pre.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("out")
    ap.add_argument("--key", help="해설지 PDF")
    ap.add_argument("--range", nargs=2, type=int, default=[1, 30], metavar=("처음", "끝"))
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--subject", help="선택과목 (없으면 파일 이름 _미적분 에서 읽음)")
    a = ap.parse_args()
    r = run(a.pdf, Path(a.out), a.key, a.range[0], a.range[1], a.dpi, a.subject)
    n = len(r["problems"])
    print(f"{a.pdf}: 문항 {n}개 · 못 찾은 번호 {r['missing'] or '없음'} · 정답 빈 칸 {r['noAnswer'] or '없음'} · 배점 빈 칸 {r['noPoints'] or '없음'}")
    return 0 if not r["missing"] else 1


if __name__ == "__main__":
    sys.exit(main())
