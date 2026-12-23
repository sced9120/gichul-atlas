"""글자 층 없는 시험지(스캔·윤곽선 글자) 밑그림 — prefill_batch.py 대신 쓴다 (AI 토큰 없음).

사용: python3 tools/prefill_scan.py <큐 id> [--split 11] [--dpi 200]
대상: pymupdf 로 글자가 0 인 시험지 (2026-12-23 점검: edu-2020-04-g3-ga/na = 200503_*, kice-2021-12-ga/na = 201203_*).
하는 일
1. 쪽을 그림으로 그려 가운데 세로줄로 두 단을 나누고, 단 왼쪽 띠를 tesseract(숫자만)로 읽어 문항 번호 위치를 찾는다
   (번호는 1,2,3… 순서대로 나와야 인정 — preprocess.find_starts 와 같은 방식).
2. 문항 영역마다 qNN.png 를 work/<id>/pre/ 에 저장하고, 전체 글을 tesseract(kor+eng)로 읽어 pre.json 의 text 에 넣는다
   (ocr: true — 한글도 틀릴 수 있는 초안. 전사는 반드시 그림 기준).
3. 정답은 해설지 글자 층(fill_nulls.key_answers — preprocess 가 틀리게 읽는 '01. 02. ② ⑤' 표도 읽음)에서, 유형은 번호 규칙(fill_nulls.std_type),
   배점은 OCR 글의 [n점] 에서 채운다. 못 읽으면 null.
4. 묶음 파일 batch-<시작>.json 밑그림을 prefill_batch.py 와 같은 형식으로 쓴다.
확인: pre/sheet.png (문항 그림 모음) 한 장을 열어 1→끝 순서·잘림을 본다. 2026-12-23 시험: 네 시험지 모두 30문항 정확히 잘림.
번호를 못 찾은 문항은 앞 문항 그림에 함께 들어 있다(보고에 적힘). 그 문항은 전사가 pages/ 쪽 그림으로 직접 본다.
그림 조각(data/math/images/<id>-fig.png)은 crop_pdf.py 로 그대로 자르면 된다(쪽 비율 좌표, 스캔 PDF 도 동작).
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pymupdf as fitz
import pytesseract
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import preprocess  # noqa: E402
from prefill_batch import load_entry, src_of  # noqa: E402
from fill_nulls import key_answers, std_type  # noqa: E402


def gray(page, dpi):
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w).copy()


def columns(a):
    """두 단 [(x0, x1)] 과 본문 세로 범위 (y0, y1). 가운데 40~60% 에서 가장 진한 세로줄(구분선)로 나누고,
    그 줄이 그어진 높이를 본문 범위로 본다(머리말·쪽 번호 상자 제외)."""
    H, W = a.shape
    ink = a < 128
    prof = ink[int(H * .1):int(H * .92)].mean(0)
    rule = max(range(int(W * .4), int(W * .6)), key=lambda x: prof[x])
    rows = np.where(ink[:, rule - 2:rule + 3].any(1))[0]
    if prof[rule] < 0.5 or not len(rows):  # 구분선 없음 → 잉크가 가장 적은 곳, 본문은 위 8%~아래 93%
        rule = min(range(int(W * .4), int(W * .6)), key=lambda x: prof[x])
        y0, y1 = int(H * .08), int(H * .93)
    else:
        runs, s0 = [], rows[0]  # 구분선이 가장 길게 이어진 구간 (첫 쪽 가운데 제목 글자는 빼기 위함)
        for p_, q_ in zip(rows, list(rows[1:]) + [None]):
            if q_ is None or q_ - p_ > 10:
                runs.append((s0, p_)); s0 = q_
        y0, y1 = max(runs, key=lambda t: t[1] - t[0])
        y0, y1 = int(y0) + 10, int(y1) - 4
    l, r = rule, rule
    while l > 0 and prof[l] > 0.02:  # 구분선 두께(기울어진 스캔 포함)만큼 비켜서 단을 자른다
        l -= 1
    while r < W - 1 and prof[r] > 0.02:
        r += 1
    return [(0, l - 4), (r + 4, W)], (y0, y1)


def number_lines(a, x0, x1, y0, y1, dpi):
    """문항 번호 줄의 윗변 y 목록. 번호는 단 왼쪽 끝에 붙고, 이어지는 줄·선택지는 들여 쓰는 것(내어쓰기)을 이용한다."""
    ink = a[y0:y1, x0:x1] < 128
    ink[:, ink.mean(0) > 0.3] = False  # 세로 줄(구분선·테두리) 지우기
    ink[ink.mean(1) > 0.6, :] = False  # 가로 줄(머리말 밑줄) 지우기
    rows = ink.any(1)
    lines, start = [], None
    for y, r in enumerate(list(rows) + [False]):
        if r and start is None:
            start = y
        elif not r and start is not None:
            if y - start >= dpi * 0.04 and y < len(rows):  # 1mm 넘는 줄만, 본문 아래 경계에 붙은 줄(꼬리말)은 뺀다
                xs = np.where(ink[start:y].any(0))[0]
                head = ink[start:y, xs[0]:xs[0] + int(ink.shape[1] * 0.12)]
                if not head.all(1).any():  # 왼쪽 끝부터 긴 가로 획 = '5지선다형'·'단답형' 상자·표 윗변 → 번호 줄 아님
                    lines.append((start, int(xs[0])))
            start = None
    if not lines:
        return []
    margin = min(x for _, x in lines)
    return [(y0 + y, x0 + x) for y, x in lines if x - margin <= dpi * 0.03]  # 왼쪽 끝 0.8mm 안


def read_number(a, y, x, dpi):
    """번호 줄 왼쪽 끝 조각을 숫자만 OCR — '12.' → 12 (못 읽으면 None)."""
    h, w = int(dpi * .25), int(dpi * .33)
    c = Image.fromarray(a[max(y - 6, 0):y + h, max(x - 6, 0):x + w])
    t = pytesseract.image_to_string(c, config="--psm 7 -c tessedit_char_whitelist=0123456789.").strip()
    m = re.match(r"(\d{1,2})", t)
    return int(m.group(1)) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("id")
    ap.add_argument("--split", type=int, default=11)
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--work", help="작업 폴더 (기본 analysis-team/work/<id>, 시험용으로 바꿀 때만)")
    a_ = ap.parse_args()
    e = load_entry(a_.id)
    lo, hi = e.get("range") or [1, e["count"]]
    want = range(lo, hi + 1)
    work = Path(a_.work) if a_.work else ROOT / "analysis-team/work" / a_.id
    pre = work / "pre"
    pre.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(ROOT / e["pdf"])

    # 1. 번호 위치 (번호 순서대로만 인정)
    regions, k = [], lo  # regions: dict(no, page, x0, x1, y0, ybot)
    imgs = {}
    for pn, page in enumerate(doc):
        if k > hi:
            break
        a = imgs[pn] = gray(page, a_.dpi)
        cols, (by0, by1) = columns(a)
        for x0, x1 in cols:
            for y, x in number_lines(a, x0, x1, by0, by1, a_.dpi):
                if k > hi:
                    break
                regions.append({"no": k, "page": pn, "x0": x0, "x1": x1, "y0": y, "ybot": by1})
                k += 1
    # 2. 영역 끝 = 같은 단 다음 번호 직전 또는 단 끝
    probs, mismatch = [], []
    for i, r in enumerate(regions):
        n = regions[i + 1] if i + 1 < len(regions) else None
        y1 = n["y0"] - 8 if n and n["page"] == r["page"] and n["x0"] == r["x0"] else r["ybot"] + 8
        a = imgs[r["page"]]
        H, W = a.shape
        y0 = max(r["y0"] - 30, 0)
        crop = Image.fromarray(a[y0:y1, r["x0"]:r["x1"]])
        img = f"q{r['no']:02d}.png"
        crop.save(pre / img)
        text = " ".join(pytesseract.image_to_string(crop, lang="kor+eng", config="--psm 6").split())
        m = re.match(r"\D{0,2}(\d{1,2})\s*[.,]", text)
        if m and int(m.group(1)) != r["no"]:  # 번호는 순서로 매긴다 — OCR 이 읽은 번호와 다르면 알린다
            mismatch.append(f"q{r['no']}≠OCR {m.group(1)}")
        pts = re.findall(r"\[\s*(\d)\s*[점섬젬]", text)
        probs.append({"no": r["no"], "page": r["page"] + 1,
                      "box": [round(r["x0"] / W, 4), round(y0 / H, 4), round(r["x1"] / W, 4), round(y1 / H, 4)],
                      "points": int(pts[-1]) if pts else None,
                      "type": std_type(r["no"], e),
                      "text": text, "ocr": True, "figureHint": None, "image": img})
    # 3. 정답 (해설지 글자 층)
    intents = preprocess.parse_key(str(ROOT / e["answer_key"]), want, e.get("subject"))[1] if e.get("answer_key") else {}
    answers = key_answers(str(ROOT / e["answer_key"]), want, e.get("subject"), {n: std_type(n, e) for n in want},
                          ["확률과통계", "미적분", "기하"]) if e.get("answer_key") else {}
    for p in probs:
        p["answer"], p["intent"] = answers.get(p["no"]), intents.get(p["no"])
    # 한눈 확인용 모음 그림: 번호 순서대로 잘렸는지 오케스트레이터가 이 한 장만 열어 본다 (AI 토큰 거의 없음)
    th = [Image.open(pre / p["image"]) for p in probs]
    if th:
        w = 300
        th = [t.convert("L").resize((w, max(1, int(t.height * w / t.width)))) for t in th]
        sheet = Image.new("L", (w * 6, 420 * ((len(th) + 5) // 6)), 255)
        for i, t in enumerate(th):
            sheet.paste(t.crop((0, 0, w, min(t.height, 420))), ((i % 6) * w, (i // 6) * 420))
        sheet.save(pre / "sheet.png")
    found = {p["no"] for p in probs}
    res = {"pdf": e["pdf"], "key": e.get("answer_key"), "range": [lo, hi], "scan": True,
           "missing": [n for n in want if n not in found],
           "noAnswer": [p["no"] for p in probs if p["answer"] is None],
           "noPoints": [p["no"] for p in probs if p["points"] is None], "problems": probs}
    (pre / "pre.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    # 4. 묶음 밑그림
    by_no = {p["no"]: p for p in probs}
    groups = [(lo, hi)] if lo > 1 else [(lo, a_.split), (a_.split + 1, hi)]  # prefill_batch.py 와 같다 (30문항 시험지는 --split 15)
    for g0, g1 in groups:
        batch = [{"id": f"{a_.id}-q{no}", "area": "math", "src": src_of(e, no), "subject": None, "unit": None,
                  "standards": [], "points": by_no[no]["points"] if no in by_no else None, "rate": None,
                  "type": by_no[no]["type"] if no in by_no else None, "answer": answers.get(no),
                  "concepts": [], "stem": "", "choices": []} for no in range(g0, g1 + 1)]
        out = work / f"batch-{g0}.json"
        out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{out}: {len(batch)}문항")
    print(f"[스캔] 번호 못 찾음 {res['missing'] or '없음'} (앞 문항 그림에 포함) · 정답 빈 칸 {res['noAnswer'] or '없음'}"
          f" · 배점 빈 칸 {res['noPoints'] or '없음'} · 번호 대조 어긋남 {mismatch or '없음'}"
          " — 배점·유형은 OCR 추정이니 전사가 그림으로 확인·수정. 어긋남이 있으면 qNN.png 를 열어 보고 고친 뒤 쓴다")
    return 1 if res["missing"] else 0  # 번호 대조 어긋남은 기울임 굵은 숫자 OCR 오독이 많다 — sheet.png 로 판단


if __name__ == "__main__":
    sys.exit(main())
