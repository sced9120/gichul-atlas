# 기출 분석 러너 — 선생님 컴퓨터에서 돌리기

`tools/runner.py` 는 작업 흐름 그래프(`docs/graph-plan.md`)를 스크립트가 직접 돌린다.
오케스트레이터 세션 없이, 칸마다 필요한 모델만 `claude -p`(선생님 Claude 구독)와 Gemini API 로 부른다.

## 왜 선생님 컴퓨터인가
클라우드 예약 작업 환경에서는 (2026-11-28 확인) `claude -p` 가 로그인되어 있지 않고, Gemini API 접속이 막혀 있다.
러너는 Claude Code 에 로그인된 컴퓨터에서 돌아야 한다. 밤에 컴퓨터가 켜져 있어야 한다.

## 처음 한 번
1. 저장소 받기: `git clone https://github.com/sced9120/gichul-atlas && cd gichul-atlas`
2. 준비: `pip3 install -r requirements.txt` · `npm ci` · Claude Code 로그인(`claude` 를 한 번 실행)
3. (선택) Gemini 키: 셸 설정 파일에 `export GEMINI_API_KEY=…` — 없으면 사다리의 gemini 칸을 건너뛰고 Claude 만 쓴다.
4. 시험: `python3 test/runner_replay.py` → "다른 문항 0개" 가 나오면 정상.

## 매일 밤 돌리기
```
cd ~/gichul-atlas && git pull -q --rebase origin main \
  && python3 tools/runner.py register && python3 tools/runner.py run --exams 4 --minutes 110
```
- **맥**: `launchd`(사용자 LaunchAgent)로 매일 00:00 에 위 명령. 
- **윈도우**: 작업 스케줄러로 매일 00:00, 같은 명령(Git Bash).
- 시험지 하나가 끝날 때마다 반영 → `npm run build && npm test` → 커밋·push. 실패하면 그 시험지 반영을 되돌린다.
- 사용 한도·마감에 닿으면 그 자리에서 멈춘다. 문항별 상태(`analysis-team/state/<id>.json`, 커밋됨)가 남아 다음 실행이 이어 한다.

## 확인
- `python3 tools/runner.py status` — 시험지별로 문항이 어느 칸에 몇 개 있는지
- `analysis-team/log/runs.md` — 실행 기록 · `analysis-team/log/costs.jsonl` — 칸마다 문항 수·토큰·시간
- `review/needs_teacher.json` — 사다리 끝까지 가도 안 된 문항, 검수 3회째 FIX, NEEDS_TEACHER

## 검증 (2026-11-28)
- `test/runner_replay.py`: 검수된 20개 시험지를 가짜 실행기로 다시 돌림, 30% 일부러 틀린 답 섞음 → 반영 599/599 가 검수본과 같음.
- 실제 모델로는 아직 돌리지 않았다 — 첫 실제 실행은 남은 고2 2026 시험지 4개로 지금 방식과 비교한다(그래프 6절 5단계).
