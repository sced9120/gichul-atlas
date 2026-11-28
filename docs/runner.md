# 기출 분석 러너 — 어느 컴퓨터에서든 돌리기 (하네스)

`tools/runner.py` 는 작업 흐름 그래프(`docs/graph-plan.md`)를 스크립트가 직접 돌린다.
`tools/harness.py` 는 그 러너를 **어느 컴퓨터에서든 같은 방식으로** 설치·점검·실행·예약하게 감싼 것이다 (맥·윈도우·리눅스).

## 왜 클라우드가 아니라 컴퓨터인가
클라우드 예약 작업 환경에서는 (2026-11-28 확인) `claude -p` 가 로그인되어 있지 않고 Gemini API 접속이 막혀 있다.
러너는 Claude Code 에 로그인된 컴퓨터에서 돈다. 예약 시각에 컴퓨터가 켜져 있어야 한다.

## 새 컴퓨터에서 — 명령 네 개
먼저 있어야 하는 것: 파이썬 3.10 이상, Node.js(LTS), git, Claude Code(`npm i -g @anthropic-ai/claude-code`, 터미널에서 `claude` 를 한 번 실행해 로그인).

```
git clone https://github.com/sced9120/gichul-atlas && cd gichul-atlas
python3 tools/harness.py setup      # .venv·패키지 설치, 도구 경로 기록 (harness.local.json)
python3 tools/harness.py doctor     # 모두 ✅ 인지 — ❌ 이면 바로 밑에 고치는 법이 나온다
python3 tools/harness.py schedule   # 매일 00:07 예약 (--time 23:30 처럼 바꿀 수 있음)
```
윈도우는 `python3` 대신 `py` 를 쓴다.

- (선택) Gemini: 저장소 폴더에 `.env.local` 파일을 만들고 `GEMINI_API_KEY=…` 한 줄. 없으면 Claude 만 쓴다.
  이 파일과 `harness.local.json`·`.venv` 는 `.gitignore` 에 있어 저장소에 올라가지 않는다.
- 손으로 한 번 돌려 보기: `python3 tools/harness.py run --exams 1 --minutes 30`
- 가상 시험(모델 안 부름): `python3 test/runner_replay.py` → "다른 문항 0개"

## 예약된 실행이 하는 일 (`harness.py run`)
1. 잠금 — 이 컴퓨터에서 앞 실행이 3시간 안에 시작해 아직 돌고 있으면 건너뜀
2. `git pull` → ① 접수(`runner.py register`) → 러너(`runner.py run`, 기본 시험지 4개·110분) — 시험지마다 맡기(아래)
3. 시험지 하나 끝날 때마다 반영 → `npm run build && npm test` → 커밋·push (실패하면 그 시험지 반영을 되돌림)
4. 사용 한도·마감에 닿으면 그 자리에서 멈춤 — 문항별 상태(`analysis-team/state/`, 커밋됨)로 다음 실행이 이어 함.
   **상태가 저장소에 있으므로 컴퓨터를 바꿔도 이어서 한다.** 단, 두 컴퓨터에 동시에 예약하지 않는다.
5. 기록: `analysis-team/log/local/<날짜>.log`(이 컴퓨터에만), `analysis-team/log/runs.md`·`costs.jsonl`(커밋됨)

## 컴퓨터 여러 대 (A 에서 돌리다 B 에서, 또는 둘 다 예약)
문항이 겹치거나 저장소가 꼬이지 않는다 (`tools/gitsync.py`, 시험 `bash test/multi_machine.sh`).
- **시험지 맡기**: 시작 전에 큐의 그 시험지에 `owner`(컴퓨터 이름)를 적어 push 한다. push 가 된 컴퓨터만 그 시험지를 하고,
  다른 컴퓨터는 건너뛴다. 맡은 컴퓨터가 꺼져 버려도 6시간이 지나면 다른 컴퓨터가 이어 받는다.
- **늘 최신 위에 반영**: 올릴 때마다 원격 main 을 받아 그 위에 결과를 다시 적용하고 push 한다. 다른 컴퓨터가 먼저 올렸으면 다시.
  문항은 id 로 바꿔 쓰므로 같은 문항이 두 번 들어가지 않는다.
- **멈출 때도 저장**: 사용 한도·마감으로 멈추면 그때까지의 문항별 상태를 올리고 맡기를 푼다. 다른 컴퓨터가 그 자리부터 이어 한다
  (끝난 묶음의 결과는 살리고, 한도에 걸린 묶음의 문항만 그 칸에 남는다).
- 컴퓨터 이름은 자동(`platform.node()`). 바꾸려면 `.env.local` 에 `RUNNER_HOST=집-맥북`.
- 예약 실행의 순서·범위: `.env.local` 에 `RUNNER_ARGS="--order newest --grade 고3"` (최신 시험부터, 고3만).
- **러너 폴더는 러너 전용**으로 둔다: 원격에 맞추느라 `git reset --hard` 를 하므로, 그 폴더에서 추적 중인 파일을 손으로 고쳐 두면
  러너가 시작하지 않고 알려 준다. 코드 작업은 다른 폴더(다른 clone)에서 한다.

검증 (2026-11-28, 가짜 실행기): A·B 동시 실행 → 시험지 6개를 나눠 함(겹침 0), A 가 한도로 중간에 멈춤 → B 가 이어 끝냄.
두 경우 모두 문항 id 중복 0 · 검수본과 다른 문항 0 · 병합 커밋 0.

## 컴퓨터가 잠자기일 때
- 맥(launchd): 예약 시각에 잠자기였으면 **깨어날 때** 실행한다. 정해진 시각에 돌리려면 시스템 설정 → 배터리(에너지) → 일정에서 자동 깨우기.
- 윈도우(작업 스케줄러): 작업 속성 → 설정 → "예약된 시작 시간을 놓친 경우 가능한 빨리 작업 시작" 을 켠다.

## 그 밖의 명령
- `python3 tools/runner.py status` — 시험지별로 문항이 어느 칸에 몇 개
- `python3 tools/harness.py schedule --remove` — 예약 해제 · `--dry-run` — 무엇을 등록할지 보기만
- `review/needs_teacher.json` — 사다리 끝까지 가도 안 된 문항, 검수 3회째 FIX, NEEDS_TEACHER

## 검증 (2026-11-28, 클라우드 리눅스에서 새 컴퓨터처럼 복사해 시험)
- setup 14초 · doctor 가 Claude 미로그인을 정확히 잡음 · schedule 은 cron/launchd(plist 형식 검사)/작업 스케줄러 명령 생성 확인
- run(가상 실행기): 최신 받기 → 접수(고3 84항목) → 러너 → 기록 · 잠금으로 겹침 건너뜀 확인
- 실제 모델·맥·윈도우에서는 아직 돌리지 않았다 — 첫 실제 실행은 남은 고2 2026 시험지 4개로 지금 방식과 비교한다.
