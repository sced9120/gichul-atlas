"""한글 수식 글꼴(HyhwpEQ) 해독 + 전사 결과의 글자 구성 대조 (작업 흐름 그래프 ⑤ 자동 대조).

한글(HWP)로 만든 시험지 PDF 는 수식 글자를 HyhwpEQ 글꼴의 사용자 영역 코드(U+E000~)로 넣는다.
코드 대응은 2026-11-28 에 inbox 의 PDF 전부(112개 코드)에서 글자 모양을 잘라 눈으로 확인하고,
검수된 599문항의 LaTeX 와 맞춰 검증했다 (test/hwpeq_check.py).

수식의 '모양'(분수·지수·근호 위치)은 글자 층에 없다. 그래서 이 파일은 수식을 LaTeX 로 되살리지 않고,
**어떤 글자가 몇 번 나오는지**(글자 주머니)를 원본과 전사 결과에서 각각 세어 비교한다.
빠지거나 더 들어간 글자가 있으면 옮겨 적기 실수일 가능성이 높다.
"""

import re
import unicodedata
from collections import Counter

# ── 사용자 영역 코드 → 글자 ──
CODE: dict[int, str] = {}
for i in range(26):
    CODE[0xE000 + i] = chr(ord("A") + i)  # 이탤릭 대문자 A~Z
    CODE[0xE0E5 + i] = chr(ord("a") + i)  # 이탤릭 소문자 a~z
for d in range(1, 10):
    CODE[0xE033 + d] = str(d)
CODE[0xE03D] = "0"
CODE.update({
    0xE03E: "!", 0xE042: "%", 0xE043: "*", 0xE044: "(", 0xE045: ")", 0xE046: "−", 0xE047: "=", 0xE048: "+",
    0xE049: "[", 0xE04A: "]", 0xE04B: "{", 0xE04C: "}", 0xE04D: "|", 0xE04F: ":", 0xE052: ",", 0xE053: ".",
    0xE054: "≠", 0xE055: "<", 0xE056: ">", 0xE05B: "∫", 0xE05C: "√", 0xE067: "∑", 0xE06E: "→",
    0xE09D: "α", 0xE09E: "β", 0xE09F: "γ", 0xE0A0: "δ", 0xE0A4: "θ", 0xE0AC: "π", 0xE0AE: "σ", 0xE0C8: "°",
})
# 모양을 만드는 부품(분수선·근호 윗줄·큰 괄호 조각·나눗셈 틀 등) — 글자 주머니에서 뺀다
SHAPE = {0xE06D, 0xE05F, 0xE065, *range(0xE078, 0xE085), *range(0xE100, 0xE111)}


def decode(text: str) -> str:
    """사용자 영역 코드를 보통 글자로. 모르는 코드는 그대로 둔다."""
    return "".join("" if ord(c) in SHAPE else CODE.get(ord(c), c) for c in text)


# ── 글자 주머니 ──
# 비교에서 빼는 것: 띄어쓰기, 괄호류(LaTeX 는 \left( 와 { } 를 자유롭게 쓰므로), 구두점
IGNORE = set(" \t\n()[]{}|,.:;·∙'\"`~…⋯⋮")  # 말줄임표는 LaTeX \cdots·…… 등 모양이 여러 가지
# 같은 뜻 다른 모양을 한 글자로
SAME = {"−": "-", "–": "-", "∙": "×", "·": "×", "≤": "≤", "≦": "≤", "≥": "≥", "≧": "≥", "′": "'", "∞": "∞"}

LATEX_SYMBOL = {
    r"\times": "×", r"\cdot": "×", r"\div": "÷", r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥", r"\ne": "≠",
    r"\neq": "≠", r"\pm": "±", r"\infty": "∞", r"\to": "→", r"\rightarrow": "→", r"\sum": "∑", r"\int": "∫",
    r"\sqrt": "√", r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ", r"\theta": "θ", r"\pi": "π",
    r"\sigma": "σ", r"\circ": "°", r"\angle": "∠", r"\triangle": "△", r"\cdots": "", r"\ldots": "", r"\prime": "'",
    r"\vec": "→", r"\overrightarrow": "→", r"\%": "%", r"\lim": "lim", r"\log": "log", r"\ln": "ln",
    r"\sin": "sin", r"\cos": "cos", r"\tan": "tan", r"\cap": "∩", r"\cup": "∪", r"\subset": "⊂",
    r"\subseteq": "⊂", r"\in": "∈", r"\notin": "∉", r"\emptyset": "∅", r"\varnothing": "∅", r"\therefore": "∴",
    r"\lnot": "~", r"\Rightarrow": "⇒", r"\Leftrightarrow": "⇔", r"\perp": "⊥", r"\parallel": "∥",
}


def latex_plain(tex: str) -> str:
    """LaTeX → 글자만 (명령은 대응 기호로, 모양 명령·괄호는 버림)."""
    s = tex.replace("$", " ")
    s = re.sub(r"\\(begin|end)\s*\{[^{}]*\}", " ", s)  # 행렬·cases 환경 이름
    s = re.sub(r"\\(text|mathrm|textrm|operatorname|mathbf|mathit)\s*\{([^{}]*)\}", r" \2 ", s)
    s = re.sub(r"\\[a-zA-Z]+|\\.", lambda m: f" {LATEX_SYMBOL.get(m.group(0), '')} ", s)
    return s.replace("^", " ").replace("_", " ").replace("&", " ")


def bag(text: str) -> Counter:
    """비교용 글자 주머니 — 한글은 음절 단위, 그 밖은 글자 단위."""
    t = unicodedata.normalize("NFC", text)
    out = Counter()
    for c in t:
        c = SAME.get(c, c)
        if c in IGNORE or c.isspace() or 0xE000 <= ord(c) <= 0xF8FF or 0x2500 <= ord(c) <= 0x257F:  # 표 선(━) 포함
            continue
        if c in "①②③④⑤":  # 선택지 번호
            continue
        out[c] += 1
    return out


def compare(pdf_text: str, transcribed: str) -> dict:
    """원본 글자 층(이미 decode 된 것) ↔ 전사 결과(LaTeX 섞인 글). 빠진 글자·더 들어간 글자와 일치율."""
    a, b = bag(pdf_text), bag(latex_plain(transcribed))
    missing, extra = a - b, b - a
    total = sum(a.values()) or 1
    return {
        "match": round(1 - (sum(missing.values()) + sum(extra.values())) / (2 * total), 4),
        "missing": "".join(sorted(missing.elements())),
        "extra": "".join(sorted(extra.elements())),
    }
