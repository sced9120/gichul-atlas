"""기출 분석 묶음 밑그림 — 정답·배점·유형·출처를 AI 없이 채운다 (토큰 절약).

사용: python3 tools/prefill_batch.py <큐 id> [--split 11]
하는 일
1. 큐의 pdf·answer_key 로 tools/preprocess.py 를 돌려 analysis-team/work/<id>/pre/ 에 pre.json 과 문항별 그림(qNN.png)을 만든다.
2. 묶음 파일 work/<id>/batch-<시작번호>.json 의 밑그림을 쓴다 (공통 1–22 는 1–11, 12–22 두 묶음, 선택과목 23–30 은 한 묶음).
   채우는 칸: id, area, src, points, type, answer.  비워 두는 칸(전사·분류 몫): stem, choices, subject, unit, standards, concepts.
3. 값을 못 뽑은 칸(null)은 보고에 번호를 적는다. 그 문항만 정답·출처 역할(haiku)에게 맡긴다.
pre.json 의 text(글자 층 초안)·figureHint·intent 는 전사·분류 역할이 참고한다.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import preprocess  # noqa: E402


def load_entry(qid: str) -> dict:
    q = json.loads((ROOT / "analysis-team/queue.json").read_text(encoding="utf-8"))
    items = q if isinstance(q, list) else q["items"]
    return next(i for i in items if i["id"] == qid)


def src_of(e: dict, no: int) -> dict:
    s = {"org": e["org"], "year": e["year"], "month": e["month"], "grade": e["grade"], "no": no}
    if e.get("subject"):
        s["subject"] = e["subject"]
    return s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("id")
    ap.add_argument("--split", type=int, default=11, help="공통 1–22 를 나눌 앞 묶음의 끝 번호")
    ap.add_argument("--dpi", type=int, default=150)
    a = ap.parse_args()
    e = load_entry(a.id)
    lo, hi = e.get("range") or [1, e["count"]]
    work = ROOT / "analysis-team/work" / a.id
    res = preprocess.run(str(ROOT / e["pdf"]), work / "pre", str(ROOT / e["answer_key"]) if e.get("answer_key") else None,
                         lo, hi, a.dpi, e.get("subject"))
    by_no = {p["no"]: p for p in res["problems"]}
    groups = [(lo, hi)] if lo > 1 else [(lo, a.split), (a.split + 1, hi)]
    for g0, g1 in groups:
        batch = []
        for no in range(g0, g1 + 1):
            p = by_no.get(no)
            if not p:
                continue
            batch.append({
                "id": f"{a.id}-q{no}",
                "area": "math", "src": src_of(e, no), "subject": None, "unit": None, "standards": [],
                "points": p["points"], "rate": None, "type": p["type"], "answer": p["answer"],
                "concepts": [], "stem": "", "choices": [],
            })
        out = work / f"batch-{g0}.json"
        out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{out.relative_to(ROOT)}: {len(batch)}문항")
    print(f"못 찾은 번호 {res['missing'] or '없음'} · 정답 빈 칸 {res['noAnswer'] or '없음'} · 배점 빈 칸 {res['noPoints'] or '없음'}")
    return 0 if not res["missing"] else 1


if __name__ == "__main__":
    sys.exit(main())
