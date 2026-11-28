"""기출 분석 러너 — 작업 흐름 그래프(docs/graph-plan.md)를 스크립트가 돌린다.

오케스트레이터 세션 없이 칸마다 필요한 모델만 부른다. 문항마다 지금 칸·사다리 수준·검수 횟수를
`analysis-team/state/<시험지 id>.json` 에 적으므로, 끊겨도 다음 실행이 같은 자리에서 이어 한다.

  python3 tools/runner.py register                 # ① inbox → 큐 (AI 없이 이름 규칙으로)
  python3 tools/runner.py run [--exec claude]      # 큐의 시험지를 그래프대로 처리
  python3 tools/runner.py status                   # 시험지별 진행 상황

실행기 (--exec)
  claude  : Claude Code 를 대화 없이 실행(`claude -p`) — 선생님 구독 한도 안에서. 사다리의 gemini 칸은 GEMINI_API_KEY 가 있을 때만.
  files   : 지시문·답을 파일로 주고받음 (work/tasks/) — claude -p 를 못 쓰는 곳에서 바깥 세션이 모델을 띄워 답할 때.
  replay  : 시험용. 검수된 문항(problems.src.json)을 모델 답처럼 돌려준다 (--inject 로 일부러 틀린 답을 섞어 되돌림 화살표 시험).
"""

import argparse
import base64
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pymupdf as fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hwpeq  # noqa: E402
import preprocess  # noqa: E402

TEAM = ROOT / "analysis-team"
QUEUE = TEAM / "queue.json"
STATE = TEAM / "state"
WORK = TEAM / "work"
SRC = ROOT / "data/math/problems.src.json"
IMAGES = ROOT / "data/math/images"
NEEDS = ROOT / "review/needs_teacher.json"
COSTS = TEAM / "log/local/costs.jsonl"  # 이 컴퓨터만의 자세한 기록 (.gitignore). 시험지별 합계는 상태 파일에
KST = dt.timezone(dt.timedelta(hours=9))

# ── 사다리 (왼쪽부터 시작, 개선이 필요할 때만 한 칸씩) ──
LADDER = {
    "transcribe": ["gemini", "sonnet-low", "sonnet-medium", "sonnet-high", "opus-medium", "opus-high"],
    "solve": ["gemini", "haiku", "sonnet-low"],
    "classify": ["opus-low", "opus-medium", "opus-high", "opus-max"],
    "light": ["sonnet-low"],
    "orbit": ["opus-low", "opus-medium", "opus-high"],
}
BATCH = {"transcribe": 5, "solve": 10, "classify": 10, "light": 15, "orbit": 8}
MAX_REVIEWS = 3
PARALLEL = int(os.environ.get("RUNNER_PARALLEL", "4"))  # 동시에 부르는 묶음 수
AUDIT_RATE = 0.10       # 가벼운 검수로 간 문항 중 오르빗도 보는 비율
MATCH_MIN = 0.95        # ⑤ 글자 주머니 일치율 하한 (그림 없는 문항)
MATCH_MIN_FIG = 0.90    # 그림 문항 (그림 속 글자만큼 원본이 많음)

# 칸 이름 — 문항의 'node' 값
PRE, TRANSCRIBE, CHECK, SOLVE, CLASSIFY, ROUTE, LIGHT, ORBIT, DONE, TEACHER = (
    "pre", "transcribe", "check", "solve", "classify", "route", "light", "orbit", "done", "teacher")


class LimitHit(Exception):
    """사용 한도 — 그 자리에서 멈추고 다음 실행이 이어 한다."""


def now() -> str:
    return dt.datetime.now(KST).strftime("%Y-%m-%dT%H:%M+09:00")


def load_json(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ═════════════════════════ ① 접수 (AI 없이) ═════════════════════════

SUBJ_EN = {"미적분": "calc", "확률과 통계": "stat", "기하": "geom", "가형": "ga", "나형": "na"}


def curriculum_of(year: int, grade: int) -> str:
    """시행 연도·학년 → 적용 교육과정 (고1 입학 연도 기준: 2025~ 2022 개정, 2018~ 2015 개정)."""
    entry = year - (grade - 1)
    return "2022" if entry >= 2025 else "2015" if entry >= 2018 else "2009"


def register() -> list[str]:
    q = load_json(QUEUE, {"items": []})
    known = {it["pdf"] for it in q["items"]}
    added = []
    papers = sorted(p for p in (ROOT / "inbox").glob("*.pdf") if not re.search(r"-+\d\.pdf$", p.name))
    groups: dict[str, list] = {}
    for p in papers:
        m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})(?:_(.+))?\.pdf", p.name)
        if not m:
            continue
        groups.setdefault(m.group(1) + m.group(2) + m.group(3), []).append((p, m))
    for base, files in sorted(groups.items()):
        y, mo, g = 2000 + int(base[:2]), int(base[2:4]), int(base[4:6])
        kice = g == 3 and mo in (6, 9, 11)
        org, year = ("kice", y + 1) if kice else ("edu", y)  # 평가원은 학년도
        name = (f"{year}학년도 대학수학능력시험" if mo == 11 else f"{year}학년도 {mo}월 모의평가") if kice \
            else f"{y}년 고{g} {mo}월 전국연합학력평가"
        stem = f"{org}-{year}-{mo:02d}" + ("" if kice else f"-g{g}")
        key_of = lambda p: next((str(k.relative_to(ROOT)) for k in sorted(p.parent.glob(p.stem + "-*1.pdf"))
                                 if re.fullmatch(re.escape(p.stem) + r"-+1\.pdf", k.name)), None)
        common_from = None
        for p, m in sorted(files, key=lambda f: (f[1].group(4) != "미적분", f[1].group(4) or "")):
            rel = str(p.relative_to(ROOT))
            tag = {"확률과통계": "확률과 통계"}.get(m.group(4), m.group(4))
            base_item = {"org": org, "year": year, "month": mo, "grade": f"고{g}", "curriculum": curriculum_of(y, g),
                         "answer_key": key_of(p), "status": "todo", "pdf": rel}
            if not tag:
                if rel in known:
                    continue
                added.append(stem)
                q["items"].append({"id": stem, "title": f"{name} 수학", "subject": None, "count": 30, **base_item})
                continue
            if common_from is None:  # 공통 1~22 는 한 번만 (선택과목 파일 아무 하나, 미적분 우선)
                common_from = p
                if not any(it["id"] == f"{stem}-common" for it in q["items"]):
                    q["items"].append({"id": f"{stem}-common", "title": f"{name} 수학(공통)", "subject": None,
                                       "range": [1, 22], "count": 22, **base_item})
                    added.append(f"{stem}-common")
            sid = f"{stem}-{SUBJ_EN.get(tag, tag)}"
            if rel in known and any(it["id"] == sid for it in q["items"]):
                continue
            q["items"].append({"id": sid, "title": f"{name} 수학({tag})", "subject": tag, "range": [23, 30],
                               "count": 8, **base_item})
            added.append(sid)
    save_json(QUEUE, q)
    return added


# ═════════════════════════ 기준 자료 (분류 후보 좁히기) ═════════════════════════

def load_standards() -> list[tuple[str, str, str]]:
    out, sub = [], None
    for fn in ("standards-2022-math.md", "standards-2022-middle.md"):
        for line in (TEAM / "reference" / fn).read_text(encoding="utf-8").splitlines():
            m = re.match(r"##\s+([^\s(]+)", line)
            if m and not line.startswith("###"):
                sub = "중학교" if "middle" in fn else m.group(1)
            m = re.match(r"-\s*(\[[^\]]+\])\s*(.+)", line)
            if m:
                out.append((m.group(1), m.group(2).strip(), sub))
    return out


STANDARDS = None
SUB_PREFIX = {"공통수학1": "10공수1", "공통수학2": "10공수2", "대수": "12대수", "미적분I": "12미적Ⅰ",
              "미적분II": "12미적Ⅱ", "확률과 통계": "12확통", "기하": "12기하", "중학교": "9수"}


def allowed_subjects(exam: dict) -> list[str]:
    """시험 학년·달로 나올 수 있는 과목 (검수된 599문항 모두 이 범위 안 — 2026-11-28 확인)."""
    g, mo, sub = exam["grade"], exam["month"], exam.get("subject")
    if g == "고1":
        return ["중학교", "공통수학1", "공통수학2"] if mo == 3 else ["공통수학1", "공통수학2"]
    if g == "고2":
        return ["공통수학1", "공통수학2"] if mo == 3 else ["대수", "미적분I", "확률과 통계"]
    if sub:  # 고3 선택과목 23~30번
        return {"미적분": ["미적분II", "미적분I"], "확률과 통계": ["확률과 통계"], "기하": ["기하"],
                "가형": ["미적분II", "확률과 통계", "기하"], "나형": ["대수", "미적분I", "확률과 통계"]}.get(sub, ["대수", "미적분I"])
    return ["대수", "미적분I"]


def candidates(exam: dict, p: dict, wide: bool) -> list[tuple[str, str]]:
    global STANDARDS
    STANDARDS = STANDARDS or load_standards()
    subs = None if wide else allowed_subjects(exam)
    pool = [s for s in STANDARDS if subs is None or any(s[0].startswith("[" + SUB_PREFIX[x]) for x in subs)]
    grams = lambda t: {t[i:i + 2] for i in range(len(t) - 1)} if (t := re.sub(r"\s", "", t)) else set()
    g = grams((p.get("intent") or "") * 2 + p.get("text", ""))
    pool.sort(key=lambda s: -len(g & grams(s[1])) / (len(grams(s[1])) ** 0.5 + 1))
    return [(c, t) for c, t, _ in pool]


def curriculum_subjects() -> list[dict]:
    return load_json(ROOT / "site/data/math/curriculum.json", {"subjects": []})["subjects"]


def standard_text(code: str) -> str:
    global STANDARDS
    STANDARDS = STANDARDS or load_standards()
    return next((t for c, t, _ in STANDARDS if c == code), "(기준 자료에 없음)")


# ═════════════════════════ 실행기 ═════════════════════════

class ClaudeExec:
    """`claude -p` — 선생님 Claude 구독으로. 그림은 Read 도구로 읽게 한다."""

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        model, _, effort = level.partition("-")
        cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json", "--tools", "Read",
               "--allowedTools", "Read", "--permission-mode", "dontAsk"]
        if effort:
            cmd += ["--effort", effort]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1800)
        out = r.stdout.strip()
        if re.search(r"usage limit|rate.?limit|5-hour limit|limit reached", out + r.stderr, re.I):
            raise LimitHit(level)
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            raise RuntimeError(f"claude 출력 해석 실패: {out[:300]} {r.stderr[:300]}")
        if j.get("is_error"):
            if re.search(r"limit", str(j.get("result")), re.I):
                raise LimitHit(level)
            raise RuntimeError(str(j.get("result"))[:300])
        u = j.get("usage", {})
        return j.get("result", ""), {"in": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                                     + u.get("cache_creation_input_tokens", 0), "out": u.get("output_tokens", 0),
                                     "usd": j.get("total_cost_usd")}


class GeminiExec:
    """Gemini API (GEMINI_API_KEY). 그림은 바로 붙여 보낸다."""
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/png",
                                                       "data": base64.b64encode(p.read_bytes()).decode()}} for p in images]
        body = json.dumps({"contents": [{"parts": parts}],
                           "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}).encode()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        req = urllib.request.Request(url, body, {"Content-Type": "application/json",
                                                 "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                j = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise LimitHit("gemini")
            raise
        text = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
        u = j.get("usageMetadata", {})
        return text, {"in": u.get("promptTokenCount", 0), "out": u.get("candidatesTokenCount", 0)}


class ReplayExec:
    """시험용: 검수된 문항을 모델 답처럼 돌려준다. inject 비율만큼 첫 시도에 일부러 틀린다."""

    def __init__(self, inject: float = 0.0, seed: int = 1):
        self.truth = {p["id"]: p for p in load_json(SRC, [])}
        self.inject, self.rnd, self.seen = inject, random.Random(seed), set()

    def _bad(self, key):
        first = key not in self.seen
        self.seen.add(key)
        return first and self.rnd.random() < self.inject

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        # 시험용: REPLAY_LIMIT_AFTER=N 이면 N번 부른 뒤 사용 한도에 걸린 것처럼 멈춘다 (컴퓨터 바꿔 이어 하기 시험)
        self.calls = getattr(self, "calls", 0) + 1
        if self.calls > (int(os.environ.get("REPLAY_LIMIT_AFTER") or 0) or 10**9):
            raise LimitHit("replay")
        role, out = task["role"], []
        for it in task["items"]:
            t = self.truth[it["id"]]
            if role == "transcribe":
                stem = t["stem"]
                if self._bad((role, it["id"])):
                    stem = re.sub(r"\d", lambda m: str((int(m.group(0)) + 1) % 10), stem, count=1)
                fig = {"x0": 0.1, "y0": 0.3, "x1": 0.9, "y1": 0.8} if t.get("figure") else None
                out.append({"no": it["no"], "stem": stem, "choices": t.get("choices"), "figure": fig,
                            "figureWidthMm": t.get("figureWidthMm")})
            elif role == "solve":
                out.append({"no": it["no"], "answer": t["answer"]})
            elif role == "classify":
                c = {k: t.get(k) for k in ("subject", "unit", "standards", "concepts", "outOfCurriculum", "alsoIn")}
                if self._bad((role, it["id"])):
                    c["unit"] = "틀린 단원"
                out.append({"no": it["no"], **c})
            else:  # light / orbit
                p = it["problem"]
                ok = p["stem"] == t["stem"] and p.get("unit") == t.get("unit")
                role_bad = "transcribe" if p["stem"] != t["stem"] else "classify"
                out.append({"no": it["no"], "verdict": "PASS" if ok else "FIX", "role": None if ok else role_bad,
                            "reason": "" if ok else "시험용 오류"})
        return json.dumps(out, ensure_ascii=False), {"in": 0, "out": 0}


class FilesExec:
    """파일로 주고받는 실행기 — 러너가 지시문 파일을 쓰고, 바깥(사람 또는 에이전트를 띄우는 세션)이 답 파일을 쓴다.
    claude -p 를 쓸 수 없는 곳에서 실제 모델로 시험할 때. 지시문: work/tasks/<번호>.prompt.md, 정보: .meta.json,
    답: .answer.txt (모델 답 그대로). 답을 기다리는 동안 러너는 멈춰 있다."""
    seq = 0

    def __init__(self):
        self.dir = WORK / "tasks"
        self.dir.mkdir(parents=True, exist_ok=True)
        import threading
        self.lock = threading.Lock()

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        for old in sorted(self.dir.glob(f"*-{task['exam']}-{task['role']}-{level}.prompt.md")):
            a = Path(str(old).replace(".prompt.md", ".answer.txt"))
            if a.exists() and old.read_text(encoding="utf-8") == prompt:
                return a.read_text(encoding="utf-8"), {"in": 0, "out": 0, "reused": True}
        with self.lock:
            FilesExec.seq += 1
            name = f"{time.strftime('%H%M%S')}-{FilesExec.seq:04d}-{task['exam']}-{task['role']}-{level}"
        base = self.dir / name
        (base.with_suffix(".prompt.md")).write_text(prompt, encoding="utf-8")
        save_json(base.with_suffix(".meta.json"), {"role": task["role"], "level": level, "exam": task["exam"],
                                                   "problems": [i["no"] for i in task["items"]],
                                                   "answer": str(base.with_suffix(".answer.txt"))})
        ans = base.with_suffix(".answer.txt")
        t_end = time.time() + 3600
        while not ans.exists():
            if time.time() > t_end:
                raise TimeoutError
            time.sleep(2)
        time.sleep(0.5)
        text = ans.read_text(encoding="utf-8")
        if text.strip().startswith("LIMIT"):
            raise LimitHit(level)
        return text, {"in": len(prompt), "out": len(text), "unit": "chars"}


def extract_json(text: str):
    """모델 답에서 JSON 배열/객체를 꺼낸다 (```json 감싸기, 앞뒤 말 허용)."""
    m = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    s = m.group(1) if m else text
    i = min([k for k in (s.find("["), s.find("{")) if k >= 0], default=-1)
    if i < 0:
        raise ValueError("JSON 없음")
    return json.JSONDecoder().raw_decode(s[i:])[0]


# ═════════════════════════ 칸별 지시문 ═════════════════════════
# 팀원이 역할 파일·기준 자료 전체를 읽지 않도록, 필요한 규칙과 자료만 지시문에 담는다.

def rules(name: str) -> str:
    """역할 파일의 규칙 부분만. 예전 방식의 입력·출력 파일 안내(work/…batch-….json)는 빼고, 답은 지시문 끝의 JSON 형식으로만."""
    t = (TEAM / "roles" / f"{name}.md").read_text(encoding="utf-8")
    t = "\n".join(l for l in t.splitlines() if not re.match(r"\s*(입력|출력|input|output)\s*:", l, re.I)
                  and not l.startswith("  `") and not re.match(r"\s*`analysis-team/reference", l))
    return re.sub(r"\n## 보고.*", "", t, flags=re.S).strip() + "\n"


def prompt_transcribe(exam, items, feedback):
    lines = [
        "너는 기출 아틀라스 기출 분석 팀의 전사 담당이다. 아래 규칙을 그대로 따른다.", "",
        rules("transcriber").split("## 칸 쓰는 법")[0],
        "파일을 만들거나 고치지 말고, 답은 맨 끝의 JSON 형식으로만 낸다.",
        "## 칸 쓰는 법 (요약)",
        "- stem: 발문. 수식은 $...$ 안 LaTeX. 조건 상자 (가)(나)·<보기> ㄱㄴㄷ 은 항목마다 줄바꿈 \\n. 발문 끝 조사까지.",
        "- choices: 선택형만 정확히 5개, ① 같은 번호는 빼고 내용만. 단답형은 null.",
        "- 쓸 수 있는 LaTeX: \\frac \\sqrt \\left( \\right) \\lim_{} \\int_{}^{} \\sum_{}^{} \\overline{} \\varnothing 같은 기본 명령.",
        "- figure: 글로 바꿀 수 없는 그래프·도형만. 있으면 **문항 그림 안에서** 그 부분의 위치를 0~1 비율로 {x0,y0,x1,y1}, 없으면 null. 글자(발문·선택지)가 섞이지 않게.",
        "- figureWidthMm: 그림이 있으면 원본에서 차지하는 폭(mm, 대개 30~60).",
        "- 문항 번호·배점 [n점] 은 옮기지 않는다.",
        "- LaTeX 띄어쓰기 명령(\\ , \\, \\; \\quad)은 쓰지 않는다 (한글 수식 변환이 받지 못함). 띄어쓰기는 수식 밖 보통 공백으로.", "",
        "각 문항의 그림 파일을 Read 로 열어 보고 옮긴다. '글자 층' 은 PDF 에서 기계로 뽑은 글자(수식 모양은 없음)로, 빠뜨린 글자가 없는지 확인할 때만 쓴다.", "",
    ]
    for it in items:
        lines += [f"### {it['no']}번 ({it['type']}, {it['points']}점)", f"그림: {ROOT / it['image']}", f"글자 층: {it['text']}"]
        if it.get("figureHint"):
            lines.append("**이 문항 영역에 그래프·도형 같은 그림이 있어 보인다.** 글로 바꿀 수 없는 그림이면 figure 를 반드시 지정한다.")
        if feedback.get(it["no"]):
            lines.append(f"**이전 결과의 지적 — 이것만 고쳐라:** {feedback[it['no']]}")
        lines.append("")
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"stem":"…","choices":[…]|null,"figure":{…}|null,"figureWidthMm":숫자|null}]')
    return "\n".join(lines)


def prompt_solve(exam, items, feedback):
    lines = ["다음 수학 문항을 직접 풀어 정답만 구하라. 선택형은 선택지 번호(1~5), 단답형은 자연수.",
             "문항 그림 파일을 Read 로 열어 원본을 보고 푼다.", ""]
    for it in items:
        lines += [f"### {it['no']}번 ({it['type']})", f"그림: {ROOT / it['image']}", f"옮긴 글: {it['stem']}",
                  f"선택지: {it.get('choices')}", ""]
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"answer":정답}]')
    return "\n".join(lines)


def prompt_classify(exam, items, feedback, wide):
    c = rules("classifier")
    pool = candidates(exam, {"intent": " ".join(i.get("intent") or "" for i in items), "text": ""}, wide)
    lines = ["너는 기출 아틀라스 기출 분석 팀의 분류 담당이다. 아래 규칙을 그대로 따른다.", "",
             c, "파일을 만들거나 고치지 말고, 답은 맨 끝의 JSON 형식으로만 낸다.",
             f"시험: {exam['title']} · 적용 교육과정 {exam['curriculum']} 개정"
             + (" — 2015·2009 개정 문항도 분류는 2022 개정 과목·성취기준으로 한다." if exam["curriculum"] != "2022" else ""),
             "기준 자료 파일이나 curriculum.json 을 열지 말고, 아래 과목·단원 목록과 성취기준 후보만 쓴다.",
             "## 과목별 단원 (unit 은 이 중 하나를 그대로, 과목의 level 이 클수록 위 과목)",
             *[f"- {s['name']} (level {s['level']}): {' / '.join(s['units'])}" for s in curriculum_subjects()
               if wide or s["name"] in allowed_subjects(exam)], "",
             "## 성취기준 후보" + (" (전체)" if wide else f" (이 시험 학년에 나오는 과목만: {', '.join(allowed_subjects(exam))})"),
             *[f"- {code} {text}" for code, text in pool], ""]
    for it in items:
        hint = [code for code, _ in candidates(exam, it, wide)[:5]]
        lines += [f"### {it['no']}번 ({it['points']}점)", f"그림: {ROOT / it['image']}", f"발문: {it['stem']}",
                  f"선택지: {it.get('choices')}", f"정답: {it.get('answer')}",
                  f"출제의도(해설지): {it.get('intent') or '없음'} · 낱말이 비슷한 후보: {' '.join(hint)}"]
        if feedback.get(it["no"]):
            lines.append(f"**이전 결과의 지적 — 이것만 고쳐라:** {feedback[it['no']]}")
        lines.append("")
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"subject":"…","unit":"…","standards":["[코드]",…],"concepts":["…"],'
                 '"outOfCurriculum":false,"alsoIn":[]}]. 후보에 맞는 코드가 없으면 그 문항은 {"no":번호,"blocked":"후보 밖"} 으로.')
    return "\n".join(lines)


def review_item(it):
    p = {k: it.get(k) for k in ("stem", "choices", "points", "answer", "subject", "unit", "standards", "concepts",
                                "outOfCurriculum", "alsoIn", "figure")}
    return p, [f"{c} {standard_text(c)}" for c in it.get("standards") or []]


def prompt_light(exam, items, feedback):
    lines = ["너는 기출 아틀라스 기출 분석 팀의 가벼운 검수 담당이다. 원본 그림은 보지 않는다(자동 대조를 이미 통과함).",
             "문항마다 분류(과목·단원·성취기준)가 발문 풀이와 맞는지, 성취기준 문장을 읽고 판정한다.",
             "과목은 '풀이에 꼭 필요한 개념 중 가장 위 과목' 규칙. 확실히 틀릴 때만 FIX.", ""]
    for it in items:
        p, st = review_item(it)
        lines += [f"### {it['no']}번", json.dumps(p, ensure_ascii=False), "성취기준 문장:", *st,
                  f"출제의도(해설지): {it.get('intent') or '없음'}", ""]
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"verdict":"PASS"|"FIX"|"NEEDS_TEACHER","role":"classify"|null,"reason":"…"}]')
    return "\n".join(lines)


def prompt_orbit(exam, items, feedback):
    o = rules("orbit")
    lines = ["너는 오르빗, 기출 아틀라스의 최종 검수 담당이다. 아래 규칙을 그대로 따른다.", "", o, "파일을 고치지 않는다. 판정은 맨 끝의 JSON 형식으로만 낸다.",
             "원본은 문항 그림 파일(Read 로 열기), 잘라 낸 그림 조각이 있으면 그것도 연다.",
             "기준 자료 파일은 열지 말고, 문항마다 아래에 적은 성취기준 문장으로 대조한다. src 는 러너가 채우므로 보지 않는다.",
             "FIX 의 role: 옮김·그림 → transcribe, 정답 → answer, 분류 → classify.", ""]
    for it in items:
        p, st = review_item(it)
        lines += [f"### {it['no']}번", f"원본 문항 그림: {ROOT / it['image']}"]
        if it.get("figure"):
            lines.append(f"그림 조각: {ROOT / 'data/math' / it['figure']}")
        lines += [json.dumps(p, ensure_ascii=False), f"해설지 정답: {it.get('key_answer')}", "성취기준 문장:", *st,
                  f"자동 대조: 일치율 {it.get('match')} · 원본에만 '{it.get('missing', '')}' · 옮긴 글에만 '{it.get('extra', '')}'", ""]
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"verdict":"PASS"|"FIX"|"NEEDS_TEACHER","role":"transcribe"|"answer"|"classify"|null,'
                 '"reason":"근거 한 줄"}]')
    return "\n".join(lines)


# ═════════════════════════ 그래프 ═════════════════════════

class Run:
    def __init__(self, ex, exam: dict, log, deadline: float):
        self.ex, self.exam, self.log, self.deadline = ex, exam, log, deadline
        self.path = STATE / f"{exam['id']}.json"
        self.st = load_json(self.path, None)
        self.work = WORK / exam["id"]
        self.limited, self.held = None, set()

    def save(self):
        save_json(self.path, self.st)

    # ②③ 전처리 — 시험지마다 한 번
    def pre(self):
        lo, hi = self.exam.get("range") or [1, self.exam.get("count", 30)]
        if self.st and (self.work / "pre.json").exists():
            return
        key = str(ROOT / self.exam["answer_key"]) if self.exam.get("answer_key") else None
        r = preprocess.run(str(ROOT / self.exam["pdf"]), self.work, key, lo, hi, 200, self.exam.get("subject"))
        if self.st:  # 상태는 있는데 작업 폴더가 지워진 경우 — 그림만 다시 만듦
            return
        probs = {}
        for p in r["problems"]:
            pid = f"{self.exam['id']}-q{p['no']}"
            probs[str(p["no"])] = {
                "id": pid, "no": p["no"], "node": TRANSCRIBE, "level": {}, "reviews": 0, "history": [],
                "image": str((self.work / p["image"]).relative_to(ROOT)), "page": p["page"], "box": p["box"],
                "text": p["text"], "type": p["type"], "points": p["points"], "key_answer": p["answer"],
                "intent": p["intent"], "figureHint": p.get("figureHint", False), "feedback": None,
            }
        for n in r["missing"]:
            probs[str(n)] = {"id": f"{self.exam['id']}-q{n}", "no": n, "node": TEACHER, "level": {}, "reviews": 0,
                             "history": ["전처리: 문항 영역을 찾지 못함"], "feedback": None}
        self.st = {"exam": self.exam["id"], "started": now(), "problems": probs}
        self.save()

    def level(self, p, role):
        return LADDER_EFF[role][min(p["level"].get(role, 0), len(LADDER_EFF[role]) - 1)]

    def bump(self, p, role, why):
        """그 역할만 사다리 한 칸. 끝이면 선생님 확인."""
        cur = p["level"].get(role, 0)
        if cur + 1 >= len(LADDER_EFF[role]):
            p["node"] = TEACHER
            p["history"].append(f"{role}: 사다리 끝 — {why}")
            return False
        p["level"][role] = cur + 1
        p["history"].append(f"{role}: {LADDER_EFF[role][cur]} → {LADDER_EFF[role][cur + 1]} ({why})")
        return True

    def call(self, role, items, make_prompt, **kw):
        """같은 수준끼리 묶어 부른다(묶음끼리는 동시에, 최대 PARALLEL 개). 결과를 번호별 dict 로."""
        from concurrent.futures import ThreadPoolExecutor
        if self.limited:  # 이미 한도에 걸림 — 이 단계에서는 더 부르지 않는다
            self.held.update(p["no"] for p in items)
            return {}
        groups = {}
        for p in items:
            groups.setdefault(self.level(p, role), []).append(p)
        chunks = [(lvl, ps[i: i + BATCH[role]]) for lvl, ps in groups.items() for i in range(0, len(ps), BATCH[role])]
        if time.time() > self.deadline:
            raise TimeoutError

        def one(lvl, chunk):
            fb = {p["no"]: p.get("feedback") for p in chunk}
            prompt = make_prompt(self.exam, chunk, fb, **kw)
            imgs = [ROOT / p["image"] for p in chunk if p.get("image")]
            task = {"role": role, "level": lvl, "exam": self.exam["id"],
                    "items": [{"id": p["id"], "no": p["no"], "problem": p} for p in chunk]}
            t0 = time.time()
            try:
                text, usage = self.ex.for_level(lvl).call(lvl, prompt, imgs, task)
                got = extract_json(text)
                return chunk, (got if isinstance(got, list) else [got]), usage, round(time.time() - t0), None
            except LimitHit as e:  # 사용 한도 — 이 묶음만 그대로 두고, 끝난 묶음 결과는 살린다
                return chunk, None, None, round(time.time() - t0), e
            except (ImportError, FileNotFoundError):
                raise  # 설치 문제는 사다리로 해결되지 않는다
            except Exception as e:  # noqa: BLE001
                return chunk, None, None, round(time.time() - t0), e

        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            outs = list(pool.map(lambda c: one(*c), chunks))
        res = {}
        for (lvl, _), (chunk, got, usage, sec, err) in zip(chunks, outs):
            if isinstance(err, LimitHit):
                self.limited = self.limited or err
                self.held.update(p["no"] for p in chunk)  # 이 문항들은 칸을 옮기지 않는다
                continue
            if err is not None:  # 형식 오류 — 여러 문항이면 하나씩 다시, 한 문항이면 그 문항만 한 칸 올린다
                self.log(f"  {role}@{lvl} 실패({len(chunk)}문항): {str(err)[:120]}")
                if len(chunk) > 1:
                    for p in chunk:
                        res.update(self.call(role, [p], make_prompt, **kw))
                else:
                    self.bump(chunk[0], role, f"답 형식 오류: {str(err)[:80]}")
                continue
            rec = {"at": now(), "role": role, "level": lvl, "problems": len(chunk), "sec": sec, **usage}
            self.st.setdefault("costs", []).append(rec)
            COSTS.parent.mkdir(parents=True, exist_ok=True)
            with COSTS.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"exam": self.exam["id"], **rec}, ensure_ascii=False) + "\n")
            for g in got:
                if isinstance(g, dict) and "no" in g:
                    try:
                        res[int(g["no"])] = g
                    except (TypeError, ValueError):
                        pass
        return res

    def step(self) -> bool:
        """한 바퀴: 칸마다 모아서 처리. 바뀐 게 있으면 True."""
        P = self.st["problems"]
        at = lambda node: [p for p in P.values() if p["node"] == node]
        moved = False

        # ④ 전사
        if ps := at(TRANSCRIBE):
            res = self.call("transcribe", ps, prompt_transcribe)
            for p in ps:
                g = res.get(p["no"])
                if p["node"] != TRANSCRIBE or p["no"] in self.held:
                    continue
                if not g:
                    self.bump(p, "transcribe", "답에 이 문항이 없음")
                    continue
                p.update(stem=g.get("stem") or "", choices=g.get("choices"), figure_box=g.get("figure"),
                         figureWidthMm=g.get("figureWidthMm"), feedback=None, node=CHECK)
            moved = True

        # ⑤ 자동 대조 (스크립트) — 그림 조각도 여기서 잘라 둔다 (오르빗이 조각을 보고 판정하도록)
        for p in at(CHECK):
            fig = bool(p.get("figure_box"))
            p["figure"] = crop_figure(self.exam, p) if fig else None
            c = hwpeq.compare(p["text_for_compare"] if "text_for_compare" in p else compare_text(p["text"]),
                              p["stem"] + " " + " ".join(p.get("choices") or []))
            p.update(match=c["match"], missing=c["missing"], extra=c["extra"])
            errs = check_fields(p)
            if p.get("figureHint") and not fig and p["level"].get("transcribe", 0) == 0:
                errs.append("원본에 그래프·도형 그림이 있어 보이는데 figure 가 없음 — 글로 바꿀 수 없는 그림이면 figure 위치를 지정")
            low = c["match"] < (MATCH_MIN_FIG if fig else MATCH_MIN)
            if low and p["level"].get("transcribe", 0) == 0:
                errs.append(f"원본 글자와 다름 — 원본에만 '{c['missing'][:40]}', 옮긴 글에만 '{c['extra'][:40]}'")
            # 한 칸 올린 뒤에도 대조가 낮으면 더 올리지 않고 오르빗 판단에 맡긴다 (위험 판정이 오르빗으로 보냄)
            # — 상용로그표처럼 옳게 옮겨도 글자 구성이 다른 문항이 있어서
            if errs:
                p["feedback"] = "; ".join(errs)
                p["node"] = TRANSCRIBE if self.bump(p, "transcribe", "자동 대조: " + errs[0][:60]) else TEACHER
            else:
                p["node"] = SOLVE
            moved = True

        # ⑥ 독립 풀이 — 이미 풀어 정답표와 맞춰 본 문항(옮김만 고쳐 다시 온 것)은 건너뛴다
        for p in at(SOLVE):
            if p.get("solved") is not None and p.get("key_answer") is not None:
                p["node"] = ROUTE if p.get("unit") and not p.get("reclassify") else CLASSIFY
        if ps := at(SOLVE):
            res = self.call("solve", ps, prompt_solve)
            for p in ps:
                if p["node"] != SOLVE or p["no"] in self.held:
                    continue
                a = (res.get(p["no"]) or {}).get("answer")
                p["solved"] = a
                p["answer"] = p["key_answer"] if p["key_answer"] is not None else a
                p["node"] = ROUTE if p.get("unit") and not p.get("reclassify") else CLASSIFY
            moved = True

        # ⑦ 분류 (후보 좁히기 — 사다리 두 칸째부터는 전체 후보)
        if ps := at(CLASSIFY):
            narrow = [p for p in ps if p["level"].get("classify", 0) == 0 and not p.get("wide")]
            wide = [p for p in ps if p not in narrow]
            for group, w in ((narrow, False), (wide, True)):
                if not group:
                    continue
                res = self.call("classify", group, prompt_classify, wide=w)
                for p in group:
                    g = res.get(p["no"])
                    if p["node"] != CLASSIFY or p["no"] in self.held:
                        continue
                    if not g or g.get("blocked"):
                        p["wide"] = True
                        self.bump(p, "classify", (g or {}).get("blocked") or "답에 이 문항이 없음")
                        continue
                    p.update({k: g.get(k) for k in ("subject", "unit", "standards", "concepts", "outOfCurriculum", "alsoIn")})
                    p["feedback"] = None
                    p["reclassify"] = False
                    p["node"] = ROUTE
            moved = True

        # ⑧ 위험 판정 (스크립트)
        for p in at(ROUTE):
            risk = self.risks(p)
            p["risk"] = risk
            p["node"] = ORBIT if risk else LIGHT
            moved = True

        # ⑨a 가벼운 검수 / ⑨b 오르빗
        for node, role, maker in ((LIGHT, "light", prompt_light), (ORBIT, "orbit", prompt_orbit)):
            if ps := at(node):
                res = self.call(role, ps, maker)
                for p in ps:
                    if p["node"] != node or p["no"] in self.held:
                        continue
                    self.verdict(p, res.get(p["no"]), role)
                moved = True
        self.save()
        if self.limited:
            err, self.limited = self.limited, None
            self.held.clear()
            raise err
        return moved

    def risks(self, p) -> list[str]:
        r = []
        if p.get("figure_box"):
            r.append("그림")
        if p.get("points") == 4:
            r.append("4점")
        if p["key_answer"] is None:
            r.append("정답표 없음")
        elif p.get("solved") is not None and str(p["solved"]) != str(p["key_answer"]):
            r.append(f"정답 불일치(정답표 {p['key_answer']} · 풀이 {p['solved']})")
        if p.get("match", 1) < 0.98:
            r.append(f"대조 {p.get('match')}")
        if p.get("alsoIn") or p.get("outOfCurriculum") or self.exam["curriculum"] != "2022":
            r.append("경계·교육과정")
        if any(v > 0 for v in p["level"].values()):
            r.append("사다리 올라감")
        if not r and random.random() < AUDIT_RATE:
            r.append("표본 감사")
        return r

    def verdict(self, p, g, role):
        p["reviews"] += 1
        v = (g or {}).get("verdict")
        p["history"].append(f"{role}#{p['reviews']}: {v} {(g or {}).get('role') or ''} {(g or {}).get('reason') or ''}".strip())
        if v == "PASS":
            p["node"] = DONE
        elif v == "NEEDS_TEACHER":
            p["node"], p["teacher_reason"] = TEACHER, (g or {}).get("reason")
        elif not g:  # 판정 없음 → 검수 쪽 수준을 올려 다시 (가벼운 검수는 오르빗으로 넘김)
            if role == "light":
                p["node"] = ORBIT
            elif not self.bump(p, role, "판정 없음"):
                p["node"] = TEACHER
        elif p["reviews"] >= MAX_REVIEWS:
            p["node"], p["teacher_reason"] = TEACHER, f"검수 {MAX_REVIEWS}회째 FIX: {g.get('reason')}"
        else:
            back = {"transcribe": TRANSCRIBE, "classify": CLASSIFY, "answer": SOLVE}.get(g.get("role"), CLASSIFY)
            p["reclassify"] = back == CLASSIFY
            r = {"answer": "solve"}.get(g.get("role"), g.get("role") or "classify")
            p["feedback"] = g.get("reason")
            p["node"] = back if self.bump(p, r, f"{role} FIX: {(g.get('reason') or '')[:60]}") else TEACHER

    def finished(self) -> bool:
        return all(p["node"] in (DONE, TEACHER) for p in self.st["problems"].values())


def compare_text(t: str) -> str:
    t = re.sub(r"^\s*\d{1,2}\s*\.", "", t)
    t = re.sub(r"\[\s*\d\s*점\s*\]", "", t)
    return t.replace("이 문제지에 관한 저작권은 한국교육과정평가원에 있습니다.", "")


def check_fields(p) -> list[str]:
    errs = []
    if not p.get("stem"):
        errs.append("발문이 비어 있음")
    if p["type"] == "선택형" and len(p.get("choices") or []) != 5:
        errs.append("선택지가 5개가 아님")
    from build_problems import to_runs  # 설치 문제(ImportError)는 여기서 그대로 터져 실행을 멈춘다 — 사다리를 올리지 않음
    try:
        to_runs(p["stem"])
        for c in p.get("choices") or []:
            to_runs(c)
    except ImportError:
        raise
    except Exception as e:
        errs.append(f"수식 변환 실패: {str(e)[:60]}")
    return errs


# ═════════════════════════ ⑩ 반영 ═════════════════════════

def crop_figure(exam, p) -> str | None:
    """전사가 준 '문항 그림 안 위치' → 쪽 좌표 → 300dpi 그림 조각."""
    b = p.get("figure_box")
    if not b:
        return None
    x0, y0, x1, y1 = p["box"]
    w, h = x1 - x0, y1 - y0
    page = fitz.open(ROOT / exam["pdf"])[p["page"] - 1]
    r = page.rect
    clip = fitz.Rect(r.x0 + (x0 + b["x0"] * w) * r.width, r.y0 + (y0 + b["y0"] * h) * r.height,
                     r.x0 + (x0 + b["x1"] * w) * r.width, r.y0 + (y0 + b["y1"] * h) * r.height)
    IMAGES.mkdir(parents=True, exist_ok=True)
    page.get_pixmap(dpi=300, clip=clip).save(IMAGES / f"{p['id']}-fig.png")
    return f"images/{p['id']}-fig.png"


def reflect(exam, st, log) -> tuple[int, int]:
    src = load_json(SRC, [])
    by_id = {x["id"]: i for i, x in enumerate(src)}
    needs = load_json(NEEDS, [])
    added = teacher = 0
    for p in sorted(st["problems"].values(), key=lambda p: p["no"]):
        if p["node"] == DONE:
            obj = {"id": p["id"], "area": "math",
                   "src": {"org": exam["org"], "year": exam["year"], "month": exam["month"], "grade": exam["grade"],
                           "no": p["no"], **({"subject": exam["subject"]} if exam.get("subject") else {})},
                   "subject": p["subject"], "unit": p["unit"], "standards": p["standards"] or [], "points": p["points"],
                   "rate": None, "type": p["type"], "answer": p["answer"], "concepts": p.get("concepts") or [],
                   "stem": p["stem"], "outOfCurriculum": bool(p.get("outOfCurriculum"))}
            if p["type"] == "선택형":
                obj["choices"] = p["choices"]
            if p.get("alsoIn"):
                obj["alsoIn"] = p["alsoIn"]
            fig = crop_figure(exam, p)  # 원격에 맞추며 그림 파일이 지워졌을 수 있어 늘 다시 자른다 (같은 결과)
            if fig:
                obj["figure"], obj["figureWidthMm"] = fig, p.get("figureWidthMm") or 45
            if p["id"] in by_id:
                src[by_id[p["id"]]] = obj
            else:
                src.append(obj)
            added += 1
        elif p["node"] == TEACHER:
            needs = [n for n in needs if n.get("id") != p["id"]]
            needs.append({"id": p["id"], "reason": p.get("teacher_reason") or (p["history"] or ["?"])[-1],
                          "history": p["history"], "at": now()})
            teacher += 1
    save_json(SRC, src)
    save_json(NEEDS, needs)
    return added, teacher


def build_ok(log) -> bool:
    b = subprocess.run("npm run build && npm test", shell=True, cwd=ROOT, capture_output=True, text=True)
    if b.returncode:
        log(f"  빌드·테스트 실패: {b.stdout[-300:]}{b.stderr[-300:]}")
    return b.returncode == 0


# ═════════════════════════ 실행기 ═════════════════════════

class ClaudeExec:
    """`claude -p` — 선생님 Claude 구독으로. 그림은 Read 도구로 읽게 한다."""

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        model, _, effort = level.partition("-")
        cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json", "--tools", "Read",
               "--allowedTools", "Read", "--permission-mode", "dontAsk"]
        if effort:
            cmd += ["--effort", effort]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1800)
        out = r.stdout.strip()
        if re.search(r"usage limit|rate.?limit|5-hour limit|limit reached", out + r.stderr, re.I):
            raise LimitHit(level)
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            raise RuntimeError(f"claude 출력 해석 실패: {out[:300]} {r.stderr[:300]}")
        if j.get("is_error"):
            if re.search(r"limit", str(j.get("result")), re.I):
                raise LimitHit(level)
            raise RuntimeError(str(j.get("result"))[:300])
        u = j.get("usage", {})
        return j.get("result", ""), {"in": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                                     + u.get("cache_creation_input_tokens", 0), "out": u.get("output_tokens", 0),
                                     "usd": j.get("total_cost_usd")}


class GeminiExec:
    """Gemini API (GEMINI_API_KEY). 그림은 바로 붙여 보낸다."""
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/png",
                                                       "data": base64.b64encode(p.read_bytes()).decode()}} for p in images]
        body = json.dumps({"contents": [{"parts": parts}],
                           "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}).encode()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        req = urllib.request.Request(url, body, {"Content-Type": "application/json",
                                                 "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                j = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise LimitHit("gemini")
            raise
        text = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
        u = j.get("usageMetadata", {})
        return text, {"in": u.get("promptTokenCount", 0), "out": u.get("candidatesTokenCount", 0)}


class ReplayExec:
    """시험용: 검수된 문항을 모델 답처럼 돌려준다. inject 비율만큼 첫 시도에 일부러 틀린다."""

    def __init__(self, inject: float = 0.0, seed: int = 1):
        self.truth = {p["id"]: p for p in load_json(SRC, [])}
        self.inject, self.rnd, self.seen = inject, random.Random(seed), set()

    def _bad(self, key):
        first = key not in self.seen
        self.seen.add(key)
        return first and self.rnd.random() < self.inject

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        # 시험용: REPLAY_LIMIT_AFTER=N 이면 N번 부른 뒤 사용 한도에 걸린 것처럼 멈춘다 (컴퓨터 바꿔 이어 하기 시험)
        self.calls = getattr(self, "calls", 0) + 1
        if self.calls > (int(os.environ.get("REPLAY_LIMIT_AFTER") or 0) or 10**9):
            raise LimitHit("replay")
        role, out = task["role"], []
        for it in task["items"]:
            t = self.truth[it["id"]]
            if role == "transcribe":
                stem = t["stem"]
                if self._bad((role, it["id"])):
                    stem = re.sub(r"\d", lambda m: str((int(m.group(0)) + 1) % 10), stem, count=1)
                fig = {"x0": 0.1, "y0": 0.3, "x1": 0.9, "y1": 0.8} if t.get("figure") else None
                out.append({"no": it["no"], "stem": stem, "choices": t.get("choices"), "figure": fig,
                            "figureWidthMm": t.get("figureWidthMm")})
            elif role == "solve":
                out.append({"no": it["no"], "answer": t["answer"]})
            elif role == "classify":
                c = {k: t.get(k) for k in ("subject", "unit", "standards", "concepts", "outOfCurriculum", "alsoIn")}
                if self._bad((role, it["id"])):
                    c["unit"] = "틀린 단원"
                out.append({"no": it["no"], **c})
            else:  # light / orbit
                p = it["problem"]
                ok = p["stem"] == t["stem"] and p.get("unit") == t.get("unit")
                role_bad = "transcribe" if p["stem"] != t["stem"] else "classify"
                out.append({"no": it["no"], "verdict": "PASS" if ok else "FIX", "role": None if ok else role_bad,
                            "reason": "" if ok else "시험용 오류"})
        return json.dumps(out, ensure_ascii=False), {"in": 0, "out": 0}


class FilesExec:
    """파일로 주고받는 실행기 — 러너가 지시문 파일을 쓰고, 바깥(사람 또는 에이전트를 띄우는 세션)이 답 파일을 쓴다.
    claude -p 를 쓸 수 없는 곳에서 실제 모델로 시험할 때. 지시문: work/tasks/<번호>.prompt.md, 정보: .meta.json,
    답: .answer.txt (모델 답 그대로). 답을 기다리는 동안 러너는 멈춰 있다."""
    seq = 0

    def __init__(self):
        self.dir = WORK / "tasks"
        self.dir.mkdir(parents=True, exist_ok=True)
        import threading
        self.lock = threading.Lock()

    def call(self, level: str, prompt: str, images: list[Path], task: dict) -> tuple[str, dict]:
        for old in sorted(self.dir.glob(f"*-{task['exam']}-{task['role']}-{level}.prompt.md")):
            a = Path(str(old).replace(".prompt.md", ".answer.txt"))
            if a.exists() and old.read_text(encoding="utf-8") == prompt:
                return a.read_text(encoding="utf-8"), {"in": 0, "out": 0, "reused": True}
        with self.lock:
            FilesExec.seq += 1
            name = f"{time.strftime('%H%M%S')}-{FilesExec.seq:04d}-{task['exam']}-{task['role']}-{level}"
        base = self.dir / name
        (base.with_suffix(".prompt.md")).write_text(prompt, encoding="utf-8")
        save_json(base.with_suffix(".meta.json"), {"role": task["role"], "level": level, "exam": task["exam"],
                                                   "problems": [i["no"] for i in task["items"]],
                                                   "answer": str(base.with_suffix(".answer.txt"))})
        ans = base.with_suffix(".answer.txt")
        t_end = time.time() + 3600
        while not ans.exists():
            if time.time() > t_end:
                raise TimeoutError
            time.sleep(2)
        time.sleep(0.5)
        text = ans.read_text(encoding="utf-8")
        if text.strip().startswith("LIMIT"):
            raise LimitHit(level)
        return text, {"in": len(prompt), "out": len(text), "unit": "chars"}


def extract_json(text: str):
    """모델 답에서 JSON 배열/객체를 꺼낸다 (```json 감싸기, 앞뒤 말 허용)."""
    m = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    s = m.group(1) if m else text
    i = min([k for k in (s.find("["), s.find("{")) if k >= 0], default=-1)
    if i < 0:
        raise ValueError("JSON 없음")
    return json.JSONDecoder().raw_decode(s[i:])[0]


# ═════════════════════════ 칸별 지시문 ═════════════════════════
# 팀원이 역할 파일·기준 자료 전체를 읽지 않도록, 필요한 규칙과 자료만 지시문에 담는다.

def rules(name: str) -> str:
    """역할 파일의 규칙 부분만. 예전 방식의 입력·출력 파일 안내(work/…batch-….json)는 빼고, 답은 지시문 끝의 JSON 형식으로만."""
    t = (TEAM / "roles" / f"{name}.md").read_text(encoding="utf-8")
    t = "\n".join(l for l in t.splitlines() if not re.match(r"\s*(입력|출력|input|output)\s*:", l, re.I)
                  and not l.startswith("  `") and not re.match(r"\s*`analysis-team/reference", l))
    return re.sub(r"\n## 보고.*", "", t, flags=re.S).strip() + "\n"


def prompt_transcribe(exam, items, feedback):
    lines = [
        "너는 기출 아틀라스 기출 분석 팀의 전사 담당이다. 아래 규칙을 그대로 따른다.", "",
        rules("transcriber").split("## 칸 쓰는 법")[0],
        "파일을 만들거나 고치지 말고, 답은 맨 끝의 JSON 형식으로만 낸다.",
        "## 칸 쓰는 법 (요약)",
        "- stem: 발문. 수식은 $...$ 안 LaTeX. 조건 상자 (가)(나)·<보기> ㄱㄴㄷ 은 항목마다 줄바꿈 \\n. 발문 끝 조사까지.",
        "- choices: 선택형만 정확히 5개, ① 같은 번호는 빼고 내용만. 단답형은 null.",
        "- 쓸 수 있는 LaTeX: \\frac \\sqrt \\left( \\right) \\lim_{} \\int_{}^{} \\sum_{}^{} \\overline{} \\varnothing 같은 기본 명령.",
        "- figure: 글로 바꿀 수 없는 그래프·도형만. 있으면 **문항 그림 안에서** 그 부분의 위치를 0~1 비율로 {x0,y0,x1,y1}, 없으면 null. 글자(발문·선택지)가 섞이지 않게.",
        "- figureWidthMm: 그림이 있으면 원본에서 차지하는 폭(mm, 대개 30~60).",
        "- 문항 번호·배점 [n점] 은 옮기지 않는다.",
        "- LaTeX 띄어쓰기 명령(\\ , \\, \\; \\quad)은 쓰지 않는다 (한글 수식 변환이 받지 못함). 띄어쓰기는 수식 밖 보통 공백으로.", "",
        "각 문항의 그림 파일을 Read 로 열어 보고 옮긴다. '글자 층' 은 PDF 에서 기계로 뽑은 글자(수식 모양은 없음)로, 빠뜨린 글자가 없는지 확인할 때만 쓴다.", "",
    ]
    for it in items:
        lines += [f"### {it['no']}번 ({it['type']}, {it['points']}점)", f"그림: {ROOT / it['image']}", f"글자 층: {it['text']}"]
        if it.get("figureHint"):
            lines.append("**이 문항 영역에 그래프·도형 같은 그림이 있어 보인다.** 글로 바꿀 수 없는 그림이면 figure 를 반드시 지정한다.")
        if feedback.get(it["no"]):
            lines.append(f"**이전 결과의 지적 — 이것만 고쳐라:** {feedback[it['no']]}")
        lines.append("")
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"stem":"…","choices":[…]|null,"figure":{…}|null,"figureWidthMm":숫자|null}]')
    return "\n".join(lines)


def prompt_solve(exam, items, feedback):
    lines = ["다음 수학 문항을 직접 풀어 정답만 구하라. 선택형은 선택지 번호(1~5), 단답형은 자연수.",
             "문항 그림 파일을 Read 로 열어 원본을 보고 푼다.", ""]
    for it in items:
        lines += [f"### {it['no']}번 ({it['type']})", f"그림: {ROOT / it['image']}", f"옮긴 글: {it['stem']}",
                  f"선택지: {it.get('choices')}", ""]
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"answer":정답}]')
    return "\n".join(lines)


def prompt_classify(exam, items, feedback, wide):
    c = rules("classifier")
    pool = candidates(exam, {"intent": " ".join(i.get("intent") or "" for i in items), "text": ""}, wide)
    lines = ["너는 기출 아틀라스 기출 분석 팀의 분류 담당이다. 아래 규칙을 그대로 따른다.", "",
             c, "파일을 만들거나 고치지 말고, 답은 맨 끝의 JSON 형식으로만 낸다.",
             f"시험: {exam['title']} · 적용 교육과정 {exam['curriculum']} 개정"
             + (" — 2015·2009 개정 문항도 분류는 2022 개정 과목·성취기준으로 한다." if exam["curriculum"] != "2022" else ""),
             "기준 자료 파일이나 curriculum.json 을 열지 말고, 아래 과목·단원 목록과 성취기준 후보만 쓴다.",
             "## 과목별 단원 (unit 은 이 중 하나를 그대로, 과목의 level 이 클수록 위 과목)",
             *[f"- {s['name']} (level {s['level']}): {' / '.join(s['units'])}" for s in curriculum_subjects()
               if wide or s["name"] in allowed_subjects(exam)], "",
             "## 성취기준 후보" + (" (전체)" if wide else f" (이 시험 학년에 나오는 과목만: {', '.join(allowed_subjects(exam))})"),
             *[f"- {code} {text}" for code, text in pool], ""]
    for it in items:
        hint = [code for code, _ in candidates(exam, it, wide)[:5]]
        lines += [f"### {it['no']}번 ({it['points']}점)", f"그림: {ROOT / it['image']}", f"발문: {it['stem']}",
                  f"선택지: {it.get('choices')}", f"정답: {it.get('answer')}",
                  f"출제의도(해설지): {it.get('intent') or '없음'} · 낱말이 비슷한 후보: {' '.join(hint)}"]
        if feedback.get(it["no"]):
            lines.append(f"**이전 결과의 지적 — 이것만 고쳐라:** {feedback[it['no']]}")
        lines.append("")
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"subject":"…","unit":"…","standards":["[코드]",…],"concepts":["…"],'
                 '"outOfCurriculum":false,"alsoIn":[]}]. 후보에 맞는 코드가 없으면 그 문항은 {"no":번호,"blocked":"후보 밖"} 으로.')
    return "\n".join(lines)


def review_item(it):
    p = {k: it.get(k) for k in ("stem", "choices", "points", "answer", "subject", "unit", "standards", "concepts",
                                "outOfCurriculum", "alsoIn", "figure")}
    return p, [f"{c} {standard_text(c)}" for c in it.get("standards") or []]


def prompt_light(exam, items, feedback):
    lines = ["너는 기출 아틀라스 기출 분석 팀의 가벼운 검수 담당이다. 원본 그림은 보지 않는다(자동 대조를 이미 통과함).",
             "문항마다 분류(과목·단원·성취기준)가 발문 풀이와 맞는지, 성취기준 문장을 읽고 판정한다.",
             "과목은 '풀이에 꼭 필요한 개념 중 가장 위 과목' 규칙. 확실히 틀릴 때만 FIX.", ""]
    for it in items:
        p, st = review_item(it)
        lines += [f"### {it['no']}번", json.dumps(p, ensure_ascii=False), "성취기준 문장:", *st,
                  f"출제의도(해설지): {it.get('intent') or '없음'}", ""]
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"verdict":"PASS"|"FIX"|"NEEDS_TEACHER","role":"classify"|null,"reason":"…"}]')
    return "\n".join(lines)


def prompt_orbit(exam, items, feedback):
    o = rules("orbit")
    lines = ["너는 오르빗, 기출 아틀라스의 최종 검수 담당이다. 아래 규칙을 그대로 따른다.", "", o, "파일을 고치지 않는다. 판정은 맨 끝의 JSON 형식으로만 낸다.",
             "원본은 문항 그림 파일(Read 로 열기), 잘라 낸 그림 조각이 있으면 그것도 연다.",
             "기준 자료 파일은 열지 말고, 문항마다 아래에 적은 성취기준 문장으로 대조한다. src 는 러너가 채우므로 보지 않는다.",
             "FIX 의 role: 옮김·그림 → transcribe, 정답 → answer, 분류 → classify.", ""]
    for it in items:
        p, st = review_item(it)
        lines += [f"### {it['no']}번", f"원본 문항 그림: {ROOT / it['image']}"]
        if it.get("figure"):
            lines.append(f"그림 조각: {ROOT / 'data/math' / it['figure']}")
        lines += [json.dumps(p, ensure_ascii=False), f"해설지 정답: {it.get('key_answer')}", "성취기준 문장:", *st,
                  f"자동 대조: 일치율 {it.get('match')} · 원본에만 '{it.get('missing', '')}' · 옮긴 글에만 '{it.get('extra', '')}'", ""]
    lines.append('답은 JSON 배열 하나만: [{"no":번호,"verdict":"PASS"|"FIX"|"NEEDS_TEACHER","role":"transcribe"|"answer"|"classify"|null,'
                 '"reason":"근거 한 줄"}]')
    return "\n".join(lines)


# ═════════════════════════ 그래프 ═════════════════════════

class Run:
    def __init__(self, ex, exam: dict, log, deadline: float):
        self.ex, self.exam, self.log, self.deadline = ex, exam, log, deadline
        self.path = STATE / f"{exam['id']}.json"
        self.st = load_json(self.path, None)
        self.work = WORK / exam["id"]
        self.limited, self.held = None, set()

    def save(self):
        save_json(self.path, self.st)

    # ②③ 전처리 — 시험지마다 한 번
    def pre(self):
        lo, hi = self.exam.get("range") or [1, self.exam.get("count", 30)]
        if self.st and (self.work / "pre.json").exists():
            return
        key = str(ROOT / self.exam["answer_key"]) if self.exam.get("answer_key") else None
        r = preprocess.run(str(ROOT / self.exam["pdf"]), self.work, key, lo, hi, 200, self.exam.get("subject"))
        if self.st:  # 상태는 있는데 작업 폴더가 지워진 경우 — 그림만 다시 만듦
            return
        probs = {}
        for p in r["problems"]:
            pid = f"{self.exam['id']}-q{p['no']}"
            probs[str(p["no"])] = {
                "id": pid, "no": p["no"], "node": TRANSCRIBE, "level": {}, "reviews": 0, "history": [],
                "image": str((self.work / p["image"]).relative_to(ROOT)), "page": p["page"], "box": p["box"],
                "text": p["text"], "type": p["type"], "points": p["points"], "key_answer": p["answer"],
                "intent": p["intent"], "figureHint": p.get("figureHint", False), "feedback": None,
            }
        for n in r["missing"]:
            probs[str(n)] = {"id": f"{self.exam['id']}-q{n}", "no": n, "node": TEACHER, "level": {}, "reviews": 0,
                             "history": ["전처리: 문항 영역을 찾지 못함"], "feedback": None}
        self.st = {"exam": self.exam["id"], "started": now(), "problems": probs}
        self.save()

    def level(self, p, role):
        return LADDER_EFF[role][min(p["level"].get(role, 0), len(LADDER_EFF[role]) - 1)]

    def bump(self, p, role, why):
        """그 역할만 사다리 한 칸. 끝이면 선생님 확인."""
        cur = p["level"].get(role, 0)
        if cur + 1 >= len(LADDER_EFF[role]):
            p["node"] = TEACHER
            p["history"].append(f"{role}: 사다리 끝 — {why}")
            return False
        p["level"][role] = cur + 1
        p["history"].append(f"{role}: {LADDER_EFF[role][cur]} → {LADDER_EFF[role][cur + 1]} ({why})")
        return True

    def call(self, role, items, make_prompt, **kw):
        """같은 수준끼리 묶어 부른다(묶음끼리는 동시에, 최대 PARALLEL 개). 결과를 번호별 dict 로."""
        from concurrent.futures import ThreadPoolExecutor
        if self.limited:  # 이미 한도에 걸림 — 이 단계에서는 더 부르지 않는다
            self.held.update(p["no"] for p in items)
            return {}
        groups = {}
        for p in items:
            groups.setdefault(self.level(p, role), []).append(p)
        chunks = [(lvl, ps[i: i + BATCH[role]]) for lvl, ps in groups.items() for i in range(0, len(ps), BATCH[role])]
        if time.time() > self.deadline:
            raise TimeoutError

        def one(lvl, chunk):
            fb = {p["no"]: p.get("feedback") for p in chunk}
            prompt = make_prompt(self.exam, chunk, fb, **kw)
            imgs = [ROOT / p["image"] for p in chunk if p.get("image")]
            task = {"role": role, "level": lvl, "exam": self.exam["id"],
                    "items": [{"id": p["id"], "no": p["no"], "problem": p} for p in chunk]}
            t0 = time.time()
            try:
                text, usage = self.ex.for_level(lvl).call(lvl, prompt, imgs, task)
                got = extract_json(text)
                return chunk, (got if isinstance(got, list) else [got]), usage, round(time.time() - t0), None
            except LimitHit as e:  # 사용 한도 — 이 묶음만 그대로 두고, 끝난 묶음 결과는 살린다
                return chunk, None, None, round(time.time() - t0), e
            except (ImportError, FileNotFoundError):
                raise  # 설치 문제는 사다리로 해결되지 않는다
            except Exception as e:  # noqa: BLE001
                return chunk, None, None, round(time.time() - t0), e

        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            outs = list(pool.map(lambda c: one(*c), chunks))
        res = {}
        for (lvl, _), (chunk, got, usage, sec, err) in zip(chunks, outs):
            if isinstance(err, LimitHit):
                self.limited = self.limited or err
                self.held.update(p["no"] for p in chunk)  # 이 문항들은 칸을 옮기지 않는다
                continue
            if err is not None:  # 형식 오류 — 여러 문항이면 하나씩 다시, 한 문항이면 그 문항만 한 칸 올린다
                self.log(f"  {role}@{lvl} 실패({len(chunk)}문항): {str(err)[:120]}")
                if len(chunk) > 1:
                    for p in chunk:
                        res.update(self.call(role, [p], make_prompt, **kw))
                else:
                    self.bump(chunk[0], role, f"답 형식 오류: {str(err)[:80]}")
                continue
            rec = {"at": now(), "role": role, "level": lvl, "problems": len(chunk), "sec": sec, **usage}
            self.st.setdefault("costs", []).append(rec)
            COSTS.parent.mkdir(parents=True, exist_ok=True)
            with COSTS.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"exam": self.exam["id"], **rec}, ensure_ascii=False) + "\n")
            for g in got:
                if isinstance(g, dict) and "no" in g:
                    try:
                        res[int(g["no"])] = g
                    except (TypeError, ValueError):
                        pass
        return res

    def step(self) -> bool:
        """한 바퀴: 칸마다 모아서 처리. 바뀐 게 있으면 True."""
        P = self.st["problems"]
        at = lambda node: [p for p in P.values() if p["node"] == node]
        moved = False

        # ④ 전사
        if ps := at(TRANSCRIBE):
            res = self.call("transcribe", ps, prompt_transcribe)
            for p in ps:
                g = res.get(p["no"])
                if p["node"] != TRANSCRIBE or p["no"] in self.held:
                    continue
                if not g:
                    self.bump(p, "transcribe", "답에 이 문항이 없음")
                    continue
                p.update(stem=g.get("stem") or "", choices=g.get("choices"), figure_box=g.get("figure"),
                         figureWidthMm=g.get("figureWidthMm"), feedback=None, node=CHECK)
            moved = True

        # ⑤ 자동 대조 (스크립트) — 그림 조각도 여기서 잘라 둔다 (오르빗이 조각을 보고 판정하도록)
        for p in at(CHECK):
            fig = bool(p.get("figure_box"))
            p["figure"] = crop_figure(self.exam, p) if fig else None
            c = hwpeq.compare(p["text_for_compare"] if "text_for_compare" in p else compare_text(p["text"]),
                              p["stem"] + " " + " ".join(p.get("choices") or []))
            p.update(match=c["match"], missing=c["missing"], extra=c["extra"])
            errs = check_fields(p)
            if p.get("figureHint") and not fig and p["level"].get("transcribe", 0) == 0:
                errs.append("원본에 그래프·도형 그림이 있어 보이는데 figure 가 없음 — 글로 바꿀 수 없는 그림이면 figure 위치를 지정")
            low = c["match"] < (MATCH_MIN_FIG if fig else MATCH_MIN)
            if low and p["level"].get("transcribe", 0) == 0:
                errs.append(f"원본 글자와 다름 — 원본에만 '{c['missing'][:40]}', 옮긴 글에만 '{c['extra'][:40]}'")
            # 한 칸 올린 뒤에도 대조가 낮으면 더 올리지 않고 오르빗 판단에 맡긴다 (위험 판정이 오르빗으로 보냄)
            # — 상용로그표처럼 옳게 옮겨도 글자 구성이 다른 문항이 있어서
            if errs:
                p["feedback"] = "; ".join(errs)
                p["node"] = TRANSCRIBE if self.bump(p, "transcribe", "자동 대조: " + errs[0][:60]) else TEACHER
            else:
                p["node"] = SOLVE
            moved = True

        # ⑥ 독립 풀이 — 이미 풀어 정답표와 맞춰 본 문항(옮김만 고쳐 다시 온 것)은 건너뛴다
        for p in at(SOLVE):
            if p.get("solved") is not None and p.get("key_answer") is not None:
                p["node"] = ROUTE if p.get("unit") and not p.get("reclassify") else CLASSIFY
        if ps := at(SOLVE):
            res = self.call("solve", ps, prompt_solve)
            for p in ps:
                if p["node"] != SOLVE or p["no"] in self.held:
                    continue
                a = (res.get(p["no"]) or {}).get("answer")
                p["solved"] = a
                p["answer"] = p["key_answer"] if p["key_answer"] is not None else a
                p["node"] = ROUTE if p.get("unit") and not p.get("reclassify") else CLASSIFY
            moved = True

        # ⑦ 분류 (후보 좁히기 — 사다리 두 칸째부터는 전체 후보)
        if ps := at(CLASSIFY):
            narrow = [p for p in ps if p["level"].get("classify", 0) == 0 and not p.get("wide")]
            wide = [p for p in ps if p not in narrow]
            for group, w in ((narrow, False), (wide, True)):
                if not group:
                    continue
                res = self.call("classify", group, prompt_classify, wide=w)
                for p in group:
                    g = res.get(p["no"])
                    if p["node"] != CLASSIFY or p["no"] in self.held:
                        continue
                    if not g or g.get("blocked"):
                        p["wide"] = True
                        self.bump(p, "classify", (g or {}).get("blocked") or "답에 이 문항이 없음")
                        continue
                    p.update({k: g.get(k) for k in ("subject", "unit", "standards", "concepts", "outOfCurriculum", "alsoIn")})
                    p["feedback"] = None
                    p["reclassify"] = False
                    p["node"] = ROUTE
            moved = True

        # ⑧ 위험 판정 (스크립트)
        for p in at(ROUTE):
            risk = self.risks(p)
            p["risk"] = risk
            p["node"] = ORBIT if risk else LIGHT
            moved = True

        # ⑨a 가벼운 검수 / ⑨b 오르빗
        for node, role, maker in ((LIGHT, "light", prompt_light), (ORBIT, "orbit", prompt_orbit)):
            if ps := at(node):
                res = self.call(role, ps, maker)
                for p in ps:
                    if p["node"] != node or p["no"] in self.held:
                        continue
                    self.verdict(p, res.get(p["no"]), role)
                moved = True
        self.save()
        if self.limited:
            err, self.limited = self.limited, None
            self.held.clear()
            raise err
        return moved

    def risks(self, p) -> list[str]:
        r = []
        if p.get("figure_box"):
            r.append("그림")
        if p.get("points") == 4:
            r.append("4점")
        if p["key_answer"] is None:
            r.append("정답표 없음")
        elif p.get("solved") is not None and str(p["solved"]) != str(p["key_answer"]):
            r.append(f"정답 불일치(정답표 {p['key_answer']} · 풀이 {p['solved']})")
        if p.get("match", 1) < 0.98:
            r.append(f"대조 {p.get('match')}")
        if p.get("alsoIn") or p.get("outOfCurriculum") or self.exam["curriculum"] != "2022":
            r.append("경계·교육과정")
        if any(v > 0 for v in p["level"].values()):
            r.append("사다리 올라감")
        if not r and random.random() < AUDIT_RATE:
            r.append("표본 감사")
        return r

    def verdict(self, p, g, role):
        p["reviews"] += 1
        v = (g or {}).get("verdict")
        p["history"].append(f"{role}#{p['reviews']}: {v} {(g or {}).get('role') or ''} {(g or {}).get('reason') or ''}".strip())
        if v == "PASS":
            p["node"] = DONE
        elif v == "NEEDS_TEACHER":
            p["node"], p["teacher_reason"] = TEACHER, (g or {}).get("reason")
        elif not g:  # 판정 없음 → 검수 쪽 수준을 올려 다시 (가벼운 검수는 오르빗으로 넘김)
            if role == "light":
                p["node"] = ORBIT
            elif not self.bump(p, role, "판정 없음"):
                p["node"] = TEACHER
        elif p["reviews"] >= MAX_REVIEWS:
            p["node"], p["teacher_reason"] = TEACHER, f"검수 {MAX_REVIEWS}회째 FIX: {g.get('reason')}"
        else:
            back = {"transcribe": TRANSCRIBE, "classify": CLASSIFY, "answer": SOLVE}.get(g.get("role"), CLASSIFY)
            p["reclassify"] = back == CLASSIFY
            r = {"answer": "solve"}.get(g.get("role"), g.get("role") or "classify")
            p["feedback"] = g.get("reason")
            p["node"] = back if self.bump(p, r, f"{role} FIX: {(g.get('reason') or '')[:60]}") else TEACHER

    def finished(self) -> bool:
        return all(p["node"] in (DONE, TEACHER) for p in self.st["problems"].values())


def compare_text(t: str) -> str:
    t = re.sub(r"^\s*\d{1,2}\s*\.", "", t)
    t = re.sub(r"\[\s*\d\s*점\s*\]", "", t)
    return t.replace("이 문제지에 관한 저작권은 한국교육과정평가원에 있습니다.", "")


def check_fields(p) -> list[str]:
    errs = []
    if not p.get("stem"):
        errs.append("발문이 비어 있음")
    if p["type"] == "선택형" and len(p.get("choices") or []) != 5:
        errs.append("선택지가 5개가 아님")
    from build_problems import to_runs  # 설치 문제(ImportError)는 여기서 그대로 터져 실행을 멈춘다 — 사다리를 올리지 않음
    try:
        to_runs(p["stem"])
        for c in p.get("choices") or []:
            to_runs(c)
    except ImportError:
        raise
    except Exception as e:
        errs.append(f"수식 변환 실패: {str(e)[:60]}")
    return errs


# ═════════════════════════ ⑩ 반영 ═════════════════════════

def crop_figure(exam, p) -> str | None:
    """전사가 준 '문항 그림 안 위치' → 쪽 좌표 → 300dpi 그림 조각."""
    b = p.get("figure_box")
    if not b:
        return None
    x0, y0, x1, y1 = p["box"]
    w, h = x1 - x0, y1 - y0
    page = fitz.open(ROOT / exam["pdf"])[p["page"] - 1]
    r = page.rect
    clip = fitz.Rect(r.x0 + (x0 + b["x0"] * w) * r.width, r.y0 + (y0 + b["y0"] * h) * r.height,
                     r.x0 + (x0 + b["x1"] * w) * r.width, r.y0 + (y0 + b["y1"] * h) * r.height)
    IMAGES.mkdir(parents=True, exist_ok=True)
    page.get_pixmap(dpi=300, clip=clip).save(IMAGES / f"{p['id']}-fig.png")
    return f"images/{p['id']}-fig.png"


def reflect(exam, st, log) -> tuple[int, int]:
    src = load_json(SRC, [])
    by_id = {x["id"]: i for i, x in enumerate(src)}
    needs = load_json(NEEDS, [])
    added = teacher = 0
    for p in sorted(st["problems"].values(), key=lambda p: p["no"]):
        if p["node"] == DONE:
            obj = {"id": p["id"], "area": "math",
                   "src": {"org": exam["org"], "year": exam["year"], "month": exam["month"], "grade": exam["grade"],
                           "no": p["no"], **({"subject": exam["subject"]} if exam.get("subject") else {})},
                   "subject": p["subject"], "unit": p["unit"], "standards": p["standards"] or [], "points": p["points"],
                   "rate": None, "type": p["type"], "answer": p["answer"], "concepts": p.get("concepts") or [],
                   "stem": p["stem"], "outOfCurriculum": bool(p.get("outOfCurriculum"))}
            if p["type"] == "선택형":
                obj["choices"] = p["choices"]
            if p.get("alsoIn"):
                obj["alsoIn"] = p["alsoIn"]
            fig = crop_figure(exam, p)  # 원격에 맞추며 그림 파일이 지워졌을 수 있어 늘 다시 자른다 (같은 결과)
            if fig:
                obj["figure"], obj["figureWidthMm"] = fig, p.get("figureWidthMm") or 45
            if p["id"] in by_id:
                src[by_id[p["id"]]] = obj
            else:
                src.append(obj)
            added += 1
        elif p["node"] == TEACHER:
            needs = [n for n in needs if n.get("id") != p["id"]]
            needs.append({"id": p["id"], "reason": p.get("teacher_reason") or (p["history"] or ["?"])[-1],
                          "history": p["history"], "at": now()})
            teacher += 1
    save_json(SRC, src)
    save_json(NEEDS, needs)
    return added, teacher


def build_ok(log) -> bool:
    b = subprocess.run("npm run build && npm test", shell=True, cwd=ROOT, capture_output=True, text=True)
    if b.returncode:
        log(f"  빌드·테스트 실패: {b.stdout[-300:]}{b.stderr[-300:]}")
    return b.returncode == 0


def git_commit(msg: str):
    subprocess.run("git add -A data site/data analysis-team review", shell=True, cwd=ROOT)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
        subprocess.run(["git", "commit", "-q", "-m", msg + "\n\nCo-Authored-By: Claude <noreply@anthropic.com>"], cwd=ROOT)
        subprocess.run("git fetch -q origin main && git rebase -q origin/main && git push -q origin HEAD:main",
                       shell=True, cwd=ROOT)


# ═════════════════════════ 실행 ═════════════════════════

class Executors:
    def __init__(self, kind: str, inject: float):
        self.kind = kind
        self.replay = ReplayExec(inject) if kind == "replay" else None
        self.files = FilesExec() if kind == "files" else None
        self.claude, self.gemini = ClaudeExec(), GeminiExec()

    def for_level(self, lvl):
        if self.replay:
            return self.replay
        if self.files:
            return self.files
        return self.gemini if lvl == "gemini" else self.claude


LADDER_EFF = LADDER


def main() -> int:
    global LADDER_EFF
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["register", "run", "status"])
    ap.add_argument("--exec", default="claude", choices=["claude", "files", "replay"])
    ap.add_argument("--exams", type=int, default=4, help="한 실행에서 시작할 시험지 수 상한")
    ap.add_argument("--minutes", type=int, default=110, help="마감(분)")
    ap.add_argument("--only", help="이 시험지 id 만 (시험용)")
    ap.add_argument("--inject", type=float, default=0.0, help="replay: 일부러 틀릴 비율")
    ap.add_argument("--no-commit", action="store_true")
    ap.add_argument("--order", default="queue", choices=["queue", "newest"], help="newest: 최신 시험부터 거꾸로")
    ap.add_argument("--grade", help="이 학년만 (예: 고3)")
    a = ap.parse_args()

    if a.cmd == "register":
        print("접수:", register() or "새 시험지 없음")
        return 0
    q = load_json(QUEUE, {"items": []})
    if a.cmd == "status":
        for it in q["items"]:
            st = load_json(STATE / f"{it['id']}.json", None)
            nodes = {}
            for p in (st or {}).get("problems", {}).values():
                nodes[p["node"]] = nodes.get(p["node"], 0) + 1
            print(f"{it['id']:28} {it['status']:5} {nodes or ''}")
        return 0

    # 쓸 수 없는 칸은 사다리에서 뺀다 (Gemini 키가 없으면 gemini 칸 없음)
    if a.exec in ("claude", "files") and not os.environ.get("GEMINI_API_KEY"):
        LADDER_EFF = {k: [x for x in v if x != "gemini"] for k, v in LADDER.items()}
    ex = Executors(a.exec, a.inject)
    deadline = time.time() + a.minutes * 60
    lines = []
    log = lambda s: (print(s, flush=True), lines.append(s))
    t0 = time.time()
    commit = not a.no_commit
    if commit:
        import gitsync
        dirty = gitsync.check_clean()
        if dirty:
            print("멈춤: 러너가 관리하지 않는 파일이 바뀌어 있음 (원격에 맞추느라 지워질 수 있어서 시작하지 않음):", dirty[:8])
            return 2

    def pick():
        """맡을 다음 시험지 (원격 최신 큐 기준 · 다른 컴퓨터가 맡은 것 제외)."""
        if commit:
            gitsync.sync()
        q = load_json(QUEUE, {"items": []})
        ok = (lambda it: gitsync.claimable(it)) if commit else (lambda it: it["status"] in ("doing", "todo"))
        exams = [it for it in q["items"] if ok(it) and (not a.only or it["id"] == a.only)
                 and (not a.grade or it["grade"] == a.grade) and it["id"] not in tried]
        mine = lambda it: it["status"] == "doing" and (not commit or it.get("owner") in (None, gitsync.HOST))
        if a.order == "newest":  # 최신 시험부터 (평가원은 학년도라 시행 연도 = 학년도 − 1). 같은 시험은 공통 먼저
            held = lambda it: (it["year"] - (1 if it["org"] == "kice" else 0), it["month"])
            exams.sort(key=lambda it: (not mine(it), [-x for x in held(it)], it["org"] != "kice",
                                       not it["id"].endswith("-common"), it["id"]))
        else:
            exams.sort(key=lambda it: not mine(it))
        return q, (exams[0] if exams else None)

    total_add = total_t = done_exams = 0
    stop, tried = None, set()
    while done_exams < a.exams and not stop:
        q, exam = pick()
        if not exam:
            break
        tried.add(exam["id"])
        if commit and not gitsync.claim(exam["id"]):
            log(f"- {now()} · {exam['id']} 은 다른 컴퓨터가 맡음 — 건너뜀")
            continue
        if commit:  # 맡기를 올린 뒤의 큐 (원격과 같음)
            eid = exam["id"]
            q = load_json(QUEUE, {"items": []})
            exam = next(it for it in q["items"] if it["id"] == eid)
        exam["status"] = "doing"
        if not commit:
            save_json(QUEUE, q)
        run = Run(ex, exam, log, deadline)
        run.pre()
        log(f"- {now()} · {exam['id']} 시작 · 문항 {len(run.st['problems'])}" + (f" · {gitsync.HOST}" if commit else ""))
        try:
            while not run.finished() and run.step():
                pass
        except LimitHit as e:
            stop = f"사용 한도({e})"
        except TimeoutError:
            stop = "마감"
        run.save()
        st = run.st
        if run.finished():
            res = {}

            def apply(exam_id=exam["id"], title=exam["title"]):
                save_json(STATE / f"{exam_id}.json", st)  # 원격에 맞춘 뒤 이 시험지 상태를 다시 씀
                qq = load_json(QUEUE, {"items": []})
                ex_ = next(it for it in qq["items"] if it["id"] == exam_id)
                res["add"], res["t"] = reflect(ex_, st, log)
                ex_.update(status="done", finished_at=now())
                ex_.pop("owner", None)
                ex_.pop("claimed_at", None)
                save_json(QUEUE, qq)
                hist = [h for p in st["problems"].values() for h in p["history"] if "→" in h]
                line = f"- {now()} · {exam_id} · 추가 {res['add']} · 확인 필요 {res['t']} · 사다리 {len(hist)}회"
                with (TEAM / "log/runs.md").open("a", encoding="utf-8") as f:
                    f.write(line + (f" · {gitsync.HOST}" if commit else "") + "\n")
                res["line"] = line

            if commit:
                try:
                    gitsync.push_change(f"기출 분석: {exam['title']} (러너)", apply, verify=lambda: build_ok(log))
                except RuntimeError as e:
                    log(f"  {exam['id']} 반영 실패: {e}")
                    gitsync.release(exam["id"], lambda: save_json(STATE / f"{exam['id']}.json", st))
                    stop = "반영 실패"
                    continue
            else:
                apply()
                save_json(QUEUE, load_json(QUEUE, {"items": []}))
            print(res["line"], flush=True)
            lines.append(res["line"])
            total_add += res["add"]
            total_t += res["t"]
            done_exams += 1
        elif commit:  # 멈춤 — 진행 상태를 올리고 맡기를 풀어 다른 컴퓨터(또는 다음 실행)가 이어 하게
            gitsync.release(exam["id"], lambda: save_json(STATE / f"{exam['id']}.json", st))
    summary = (f"- {now()} · 러너 실행 요약 · 시험지 {done_exams}개 끝 · 추가 {total_add} · 확인 필요 {total_t} · "
               f"{round((time.time() - t0) / 60)}분" + (f" · 멈춤: {stop}" if stop else "") + (f" · {gitsync.HOST}" if commit else ""))
    print(summary, flush=True)
    if commit:
        def apply_log():
            with (TEAM / "log/runs.md").open("a", encoding="utf-8") as f:
                f.write(summary + "\n")
        gitsync.push_change("기출 분석 러너: 실행 기록", apply_log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
