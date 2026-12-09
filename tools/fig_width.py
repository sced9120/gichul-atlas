"""그림 조각의 A4 기준 폭(mm) 계산 — figureWidthMm 를 손으로 재지 않는다.

사용: python3 tools/fig_width.py <그림.png> <원본 pdf> [--dpi 300]
잉크(흰 바탕이 아닌 부분) 가로 실측 mm. 원본 쪽이 A3(너비 700pt 초과)면 ÷√2 한 값을 반올림해 출력한다 (선생님 결정 2026-12-05).
"""
import argparse
import math

import pymupdf as fitz
from PIL import Image


def width_mm(png: str, pdf: str, dpi: int = 300) -> int:
    im = Image.open(png).convert("L").point(lambda v: 255 if v > 245 else 0)
    box = im.point(lambda v: 255 - v).getbbox()
    ink = (box[2] - box[0]) / dpi * 25.4 if box else 0
    a3 = fitz.open(pdf)[0].rect.width > 700
    return round(ink / math.sqrt(2) if a3 else ink)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("png")
    ap.add_argument("pdf")
    ap.add_argument("--dpi", type=int, default=300)
    a = ap.parse_args()
    print(width_mm(a.png, a.pdf, a.dpi))


if __name__ == "__main__":
    main()
