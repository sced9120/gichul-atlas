#!/bin/bash
# 여러 컴퓨터 시험 — 원격 저장소 하나에 컴퓨터 A·B 를 흉내 낸 두 복사본을 만들고, 가짜 실행기(replay)로
#   1) A·B 를 동시에 돌려 같은 시험지를 겹쳐 하지 않는지 (맡기)
#   2) A 가 사용 한도로 중간에 멈추면 B 가 그 자리에서 이어 하는지 (진행 상태 저장)
# 를 본다. 통과: 시험지 6개 모두 done · 맡기 남음 없음 · 문항 id 중복 0 · 검수본과 다른 문항 0 · 병합 커밋 0
#   bash test/multi_machine.sh
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
IDS='edu-2025-03-g1 edu-2025-06-g1 edu-2025-09-g1 edu-2025-10-g1 edu-2024-03-g2 edu-2024-06-g2'

setup() {
  rm -rf "$T"/*
  git clone -q --bare "$ROOT" "$T/origin.git"
  git clone -q "$T/origin.git" "$T/seed"
  (cd "$T/seed" && IDS="$IDS" python3 - <<'P'
import json, os
q = json.load(open('analysis-team/queue.json'))
ids = os.environ['IDS'].split()
for it in q['items']:
    it['status'] = 'todo' if it['id'] in ids else ('done' if it['status'] == 'done' else 'skip')
    it.pop('owner', None); it.pop('claimed_at', None)
json.dump(q, open('analysis-team/queue.json', 'w'), ensure_ascii=False, indent=1)
P
  git -c user.name=t -c user.email=t@t commit -qam "시험: 6개 todo" && git push -q origin HEAD:main)
  for h in A B; do git clone -q "$T/origin.git" "$T/$h"; ln -s "$ROOT/node_modules" "$T/$h/node_modules"; done
}

verify() {
  rm -rf "$T/check" && git clone -q "$T/origin.git" "$T/check"
  (cd "$T/check" && IDS="$IDS" ROOT="$ROOT" python3 - <<'P'
import json, os, collections, sys
q = json.load(open('analysis-team/queue.json'))['items']
ids = os.environ['IDS'].split()
st = collections.Counter(i['status'] for i in q if i['id'] in ids)
owners = [i['id'] for i in q if i.get('owner')]
src = json.load(open('data/math/problems.src.json'))
truth = {p['id']: p for p in json.load(open(os.environ['ROOT'] + '/data/math/problems.src.json'))}
ig = ('figure', 'figureWidthMm')
dup = [k for k, v in collections.Counter(p['id'] for p in src).items() if v > 1]
diff = sum({k: v for k, v in truth[p['id']].items() if k not in ig} != {k: v for k, v in p.items() if k not in ig}
           for p in src if p['id'] in truth)
print(f"   시험지 {dict(st)} · 맡기 남음 {owners} · 문항 {len(src)} · 중복 {dup} · 검수본과 다름 {diff}")
sys.exit(0 if st.get('done') == 6 and not owners and not dup and not diff else 1)
P
  ) && [ "$(cd "$T/check" && git log --merges --oneline | wc -l)" = 0 ]
}

echo "1) A·B 동시에"
setup
(cd "$T/A" && RUNNER_HOST=A python3 tools/runner.py run --exec replay --inject 0.2 --exams 10 > "$T/A.log" 2>&1) &
(cd "$T/B" && RUNNER_HOST=B python3 tools/runner.py run --exec replay --inject 0.2 --exams 10 > "$T/B.log" 2>&1) &
wait
echo "   A $(grep ' 추가 ' "$T/A.log" | grep -vc 요약)개 · B $(grep ' 추가 ' "$T/B.log" | grep -vc 요약)개 · 건너뜀 $(cat "$T"/[AB].log | grep -c '건너뜀')번"
verify

echo "2) A 가 한도로 멈춤 → B 가 이어 하기"
setup
(cd "$T/A" && RUNNER_HOST=A REPLAY_LIMIT_AFTER=5 RUNNER_PARALLEL=2 python3 tools/runner.py run --exec replay --inject 0.2 --exams 10 > "$T/A.log" 2>&1)
grep -q "멈춤: 사용 한도" "$T/A.log"
(cd "$T/B" && RUNNER_HOST=B python3 tools/runner.py run --exec replay --inject 0.2 --exams 10 > "$T/B.log" 2>&1)
verify
echo "통과"
