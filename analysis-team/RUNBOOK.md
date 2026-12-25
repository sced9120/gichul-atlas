# 기출 분석 팀 — 실행 절차 (오케스트레이터용)

예약 작업이 매일 **00:00·04:00(서울)에 만져보는 수학 밤 제작과 동시에** 시작해 이 문서를 따라 기출 문항을 분석해 넣는다.
(2026-11-08 선생님 결정: 두 작업은 저장소가 달라 동시에 해도 릴레이와 결과·토큰이 같으므로 동시에 시작한다. 한 실행은 **2시간**, 그 안에서 **시험지 6개(묶음 12개)까지**.)
(2026-11-08 선생님 결정 — 사용 한도: 이날 낮 실행이 시험지 약 6개(약 180문항)를 처리하다 5시간 사용 한도에 걸렸다. 그 2/3 인 **시험지 4개 = 120문항 = 묶음 8개**를 한 실행의 상한으로 한다. 시간이 남아도 더 잡지 않는다.)
(2026-12-09 선생님 결정 — 토큰 절감 1~6번 적용: 정답·배점·출처 스크립트화, 전사 초안·문항별 그림, 과목별 성취기준 발췌, 짧은 보고, 시작 수준 조정, 상한 시험지 6개·묶음 12개·180문항으로 상향. 아래 3절이 최신이다.)
오케스트레이터(이 문서를 읽는 세션)는 직접 옮기거나 분류하지 않고 팀원에게 맡기고, 점검·판정·기록·커밋만 한다.
**밤 실행은 선생님께 메시지를 보내지 않는다.** 결과는 로그에 쌓고, 오르빗 아침 브리핑(math-platform `hands-on-team/MORNING.md`)이 함께 보고한다.

## 0. 준비
1. 저장소 루트에서 `git pull --rebase origin main`.
2. `pip install --break-system-packages -r requirements.txt pymupdf` (이미 있으면 넘어감), `npm ci`.
3. **시작 시각 기록**: `date` 로 지금 시각(서울)을 적어 두고, **마감 = 시작 + 1시간 50분** 으로 정한다(커밋·push 까지 2시간 안에 끝냄).
   04시 실행은 06:10 아침 브리핑 전에 끝나야 하므로 마감을 넘기지 않는다.
4. **겹침 방지**: `analysis-team/state.json` 의 `last_run_started_at` 이 3시간 안이고 그 뒤에 적힌 `last_run_finished_at` 이 없으면 `log/runs.md` 에 "건너뜀: 직전 실행 진행 중" 한 줄만 남기고 끝낸다. 아니면 지금 시각(+09:00)으로 바꾸고 커밋·푸시한 뒤 시작한다. 실행을 마치면 `last_run_finished_at` 을 적어 함께 푸시한다.
5. 팀원: 사용 가능한 에이전트에 `gichul-haiku` … `gichul-opus-max` 가 있으면 그 이름으로 부른다.
   없으면 `general-purpose` 에이전트에 `model` 을 지정하고, 지시 첫머리에 `.claude/agents/gichul-<모델>-<수준>.md` 본문을 붙인다.
   이때 effort 는 지정되지 않으므로 기록에 "(수준 지정 불가 — 모델만 적용)" 이라고 적는다.

## 1. 오늘 할 시험지 고르기 — `analysis-team/queue.json`
1. `inbox/` 에 큐에 없는 PDF 가 있으면 **접수**(roles/registrar.md, 사다리: 접수)를 맡겨 시험지 정보를 큐에 `todo` 로 등록한다.
   시험지와 정답표가 한 쌍이 되도록 묶는다. 정답표가 없으면 `answer_key: null`.
2. `doing` 항목이 있으면 그 시험지의 `next_no` 번부터 이어서 한다. 없으면 `todo` 첫 항목을 `doing` 으로, `next_no` 를 `range[0]`(없으면 1)로 바꾼다.
   마지막 번호는 `range[1]`(없으면 `count`)이다.
3. 할 것이 없으면 `log/runs.md` 에 "원본 없음 — inbox 에 시험지 PDF 필요" 를 남기고 끝낸다.

## 2. 수준 사다리 (선생님 지시: 가장 낮은 수준에서 시작, 개선이 필요할 때만 한 칸씩)

| 역할 | 파일 | 잘하는 모델 | 사다리 (왼쪽부터) |
|---|---|---|---|
| 접수 | roles/registrar.md | Haiku — 표지 읽고 칸 채우기 | haiku → sonnet-low |
| 전사 | roles/transcriber.md | Sonnet — 많은 양을 정확히 옮기기 | sonnet-low → sonnet-medium → sonnet-high → opus-medium → opus-high |
| 정답·출처 | roles/keyer.md | Haiku — 표에서 옮겨 적기 | haiku → sonnet-low |
| 분류 | roles/classifier.md | Opus — 교육과정 판단 | opus-low → opus-medium → opus-high → opus-max |
| 오르빗 | roles/orbit.md | Opus — 원본과 대조·판정 | opus-low → opus-medium → opus-high |

- 이번 실행에서 역할은 **첫 칸에서 시작**한다. 단, 지금까지의 기록(전사 FIX 는 대부분 q7·q12·q19~q30 처럼 뒤쪽·4점 문항, 분류 FIX 도 같은 쪽에 몰림)에 따라 **시작 칸을 이렇게 둔다** (선생님 결정 2026-12-09, 한 칸 올려 다시 도는 것보다 처음부터 맞추는 쪽이 싸다):
  - 전사: 공통 1–11 → sonnet-low, **공통 12–22·선택과목 23–30 → sonnet-medium 에서 시작**
  - 분류: 공통 1–22 → opus-low(한 번에 맡김), **선택과목 23–30 → opus-medium 에서 시작**
  - 오르빗: 공통 → opus-low, 선택과목 → opus-medium
  - 정답·출처: 스크립트가 채우므로 빈 칸 문항이 있을 때만 haiku
  - 시험지 계열(교육청/평가원·과목)에서 FIX 가 한 묶음에 3건 넘게 나오면 그 계열의 다음 시험지는 해당 역할을 한 칸 올려 시작하고 runs.md 에 적는다.
- **한 칸 올리는 경우** (그 역할만):
  1. 팀원이 `BLOCKED` 로 보고
  2. 자동 점검(3-4번) 실패 — 오류가 난 칸을 맡은 역할
  3. 오르빗 `FIX` — 지적받은 역할. 특히 **글로 옮길 수 있는 내용(발문·선택지·조건·표)이 그림으로 저장된 경우**, 수식이 틀리거나 빠진 경우는 전사, 과목·단원·성취기준이 틀린 경우는 분류
  4. 오르빗 보고가 근거 없이 모호하거나 원본 대조를 하지 않음 → 오르빗
- 올릴 때는 이전 결과물·오류·지적 사항을 함께 넘기고 "지적된 것만 고쳐라" 라고 지시한다.
- 올릴 때마다 `log/<시험지 id>.md` 에 `역할: 이전 → 다음 (이유)` 한 줄을 남긴다.
- 사다리 끝에서도 실패한 문항은 `review/needs_teacher.json` 으로 보내고 나머지를 계속한다.

## 3. 한 번의 실행 = 2시간 · 시험지 6개까지
**묶음** = 한 시험지의 15문항(1–15, 16–30). 팀원 하나가 맡는 단위는 지금처럼 최대 15문항이다(정확도 유지).
한 실행에서는 묶음 여러 개를 **동시에** 돌린다.

### 3-0. 계획
1. 큐에서 `doing` → `todo` 순서로 시험지를 고른다. **상한: 시험지 6개(묶음 12개, 180문항)** (선생님 결정 2026-12-09: 정답·출처를 스크립트로 바꾸고 읽는 자료를 줄여 문항당 토큰이 줄었으므로 4개 → 6개. 5시간 사용 한도에 걸리면 4절 사용 한도 규칙대로 멈춘다). 앞 실행이 남긴 미완 묶음(오르빗 재검수만 남은 문항 포함)도 이 상한에 넣어 센다. 상한에 닿으면 시간이 남아도 새 묶음을 시작하지 않는다.
2. 동시에 진행하는 묶음은 **최대 4개**(시험지 2개분). 한 묶음이 끝나면(반영까지) 다음 묶음을 시작한다.
3. **마감 30분 전**부터는 새 묶음을 시작하지 않고, 진행 중인 묶음의 검수·반영만 끝낸다. 끝내지 못한 묶음은 반영하지 않고 큐의 `next_no` 를 그 묶음 첫 번호로 둔다(다음 실행이 이어 함).
4. **사용 한도 오류**(팀원이 `rate_limit`·`usage limit`·`5-hour limit` 로 끝남)가 나면 그 즉시 새 일을 시작하지 않는다. 이미 오르빗 PASS 를 받은 묶음만 반영·커밋·push 하고, 끝내지 못한 묶음은 큐 `next_no` 를 그 묶음 첫 번호로 두며(재검수만 남은 문항은 `log/<id>.md` 에 남은 일로 적음), runs.md 에 `사용 한도 — <완료 묶음>/<계획 묶음>` 을 적고 끝낸다. 같은 실행 안에서 다시 시도하지 않는다.
5. 검수를 줄여 속도를 내지 않는다. 오르빗은 모든 문항을 원본과 대조하고 정답을 직접 풀고, **성취기준 코드 문장을 기준 자료에서 찾아 문항과 맞춰 본다**.

### 3-1. 묶음 하나의 절차
작업 폴더: `analysis-team/work/<시험지 id>/` (커밋하지 않음, .gitignore). 묶음 파일: `work/<id>/batch-<시작번호>.json` (실행마다 새로 만든다. 이전 실행이 남긴 것은 지운다.)

1. **밑그림 만들기 (오케스트레이터, 시험지마다 한 번, AI 토큰 없음)** — `python3 tools/prefill_batch.py <큐 id>`.
   `work/<id>/pre/` 에 문항별 그림(`qNN.png`)·글자 층 초안·해설 출제 의도(`pre.json`)가 만들어지고, 묶음 파일 `batch-<시작번호>.json` 에 `id`·`src`·`points`·`type`·`answer` 가 채워진다(기존 90문항과 대조해 전부 일치).
   쪽 그림이 필요하면(문항 그림이 잘렸을 때 등) `python3 tools/pdf_pages.py <큐의 pdf> analysis-team/work/<id>/pages --dpi 200`, 정답표 쪽은 `... <큐의 answer_key> analysis-team/work/<id>/key --dpi 150`.
2. **전사** — 묶음 범위 15문항(공통은 1–11, 12–22). 밑그림의 `stem`·`choices`(와 그림 칸)를 채운다. 형식은 roles/transcriber.md, 그림 조각은 `data/math/images/<문항 id>-fig.png`, 그림 폭은 `tools/fig_width.py`.
3. **정답·출처 빈 칸** — 밑그림에서 `answer` 가 `null` 이거나 `points` 가 `null` 인 문항이 있을 때만 haiku 에게 그 문항만 맡긴다. 없으면 건너뛴다.
4. **분류** — 과목·단원·성취기준·개념·교육과정 외 여부를 채운다(중학교 문항은 classifier.md 규칙 6). 같은 파일을 고친다. 분류자는 `reference/excerpts/<과목>.md`(과목별 발췌)를 읽는다. 기준 자료를 고쳤으면 `python3 tools/split_standards.py` 로 발췌본을 다시 만든다. 공통 1–22 는 두 묶음을 한 분류자에게 한 번에 맡겨도 된다(최대 24문항).
5. **자동 점검 (오케스트레이터)** — `python3 tools/check_problems.py analysis-team/work/<id>/batch-<시작번호>.json`, 그리고 각 성취기준 코드가 기준 자료에 있는지·첫 코드의 영역/단원이 문항 unit 과 맞는지 확인한다.
   실패하면 오류 칸의 역할을 한 칸 올려 고치게 하고 다시 점검한다.
6. **오르빗 검수** — 쪽 그림, 그림 조각, 묶음 파일을 주고 문항마다 `PASS`/`FIX`/`NEEDS_TEACHER` 판정을 받는다.
   `FIX` 문항만 해당 역할을 한 칸 올려 고치고 5번부터 다시. **오르빗 검수는 묶음당 최대 3회.** 3회째도 FIX 인 문항은 `needs_teacher`.
7. **반영 (오케스트레이터만, 한 번에 한 묶음씩 차례로)** — 여러 묶음이 같은 파일을 동시에 고치지 않도록 반영은 오케스트레이터가 순서대로 한다.
   - `PASS` 문항을 `data/math/problems.src.json` 에 추가(같은 id 가 있으면 바꿔 넣기).
   - `NEEDS_TEACHER` 문항은 `review/needs_teacher.json` 에 이유와 함께 추가. 그 문항의 그림 조각은 남겨 둔다.
   - `npm run build && npm test` (실패하면 그 묶음 반영을 되돌리고 그 문항들을 needs_teacher 로).
   - **커밋 직전에 한 번 더:** 여러 묶음(예: 공통과 미적분)을 한 커밋에 담을 때는 마지막 묶음까지 반영한 뒤 `npm run build && npm test` 를 다시 돌리고, 통과했을 때만 커밋한다. 마지막 빌드 뒤에 `problems.src.json` 을 고쳤으면 다시 돌린다.
   - 새 그림이 있으면 `git status` 로 원본(`data/math/images/<문항 id>-fig.png`)이 커밋에 들어가는지 확인한다. `site/data/math/images/` 의 복사본만 있으면 Actions 빌드가 그림을 못 찾아 실패한다.
   - 큐 갱신: `next_no` 를 다음 번호로. 시험지 끝까지 했으면 `status: done`, `finished_at`.
   - 오르빗 보고 전문을 `log/<id>.md` 끝에 붙인다.
   - **시험지 하나가 끝날 때마다 커밋·push** 한다(4절 방식). 실행이 중간에 끊겨도 끝난 시험지는 남는다.

## 4. 기록·커밋 (메시지 보내지 않음)
- `log/runs.md` 끝에 시험지(또는 묶음)마다 한 줄:
  `- 2026-11-08T00:52+09:00 · <시험지 id> <시작번호>–<끝번호> · 추가 <n> · 확인 필요 <m> · 수준: 전사 sonnet-low→sonnet-medium, 분류 opus-low, 오르빗 opus-low`
  실행 끝에 요약 한 줄: `- <시각> · 실행 요약 · 시험지 <k>개 · 추가 <n> · 확인 필요 <m> · 걸린 시간 <분>`
  실패·중단도 이유와 함께 한 줄 남긴다.
- `git add -A data site/data analysis-team review` (analysis-team/work 와 inbox 의 PDF 는 이미 저장소에 있거나 무시됨)
- 커밋 메시지: `기출 분석: <시험지 이름> <시작>–<끝>번` + 빈 줄 + 오르빗 판정 한 줄 + 빈 줄 + `Co-Authored-By: Claude <noreply@anthropic.com>`
- `git fetch origin main && git rebase origin/main && git push origin HEAD:main`. 충돌이면 한 번만 다시, 그래도 안 되면 `analysis/<id>` 브랜치로 푸시하고 runs.md 에 적는다.
- `SendUserMessage`·`SendUserFile` 은 쓰지 않는다.

## 5. 금지
- 사이트 화면(`site/*.html`, `site/js/app.js`, `site/assets/`)과 엔진(`site/js/exam-hwpx.mjs`, `tools/build_problems.py`)은 고치지 않는다. 엔진이 막으면 needs_teacher 로 남긴다.
- 문항 내용을 지어내지 않는다. 원본에서 읽을 수 없으면 needs_teacher.
- 출처 문구는 `src` 필드로만 쓴다(`format_source`). `source` 칸을 직접 쓰지 않는다.
- 팀원 한 명에게 한 번에 15문항을 넘겨 맡기지 않는다(묶음 단위). 실행 전체는 2시간 마감을 넘기지 않는다.

## 6. 기준 자료가 없을 때
- `analysis-team/reference/standards-2022-math.md` (2022 개정 수학 성취기준 코드·문장, 공식 원문 출처 포함)가 없으면
  분류 전에 `gichul-opus-high` 에게 공식 원문(교육부 고시 수학과 교육과정)을 조사해 이 파일을 만들게 한다. 출처를 반드시 적는다.
- 2015·2009 개정 문항이면 `reference/legacy-map.md` 를 쓰고, 없거나 해당 단원이 없으면 같은 방식으로 추가한다.
- 기준 자료를 처음 만든 실행에서는, `data/math/problems.src.json` 에 `standards` 가 비어 있는 기존 문항도 분류 역할에게 맡겨 채우고 오르빗 검수를 거쳐 반영한다(묶음 하나로 친다).

## 7. 개선 적용 (2026-12-23, `analysis-team/PLAN.md` 참고 — 위와 다르면 이 절이 우선)
- 밑그림: 30문항 시험지는 `prefill_batch.py <id> --split 15`, 이어서 항상 `python3 tools/fill_nulls.py <id>`. 글자 층 없는 PDF 는 `tools/prefill_scan.py <id> --split 15` 뒤 `pre/sheet.png` 확인.
- 2015 개정 분류·검수는 `python3 tools/split_legacy.py` 발췌(`reference/legacy-excerpts/`)만 읽힌다.
- 팀원 지시에는 파일 경로를 `analysis-team/work/<id>/…` 전체로 적는다(`work/…` 로 줄여 적어 검수가 막힌 적 있음).
- 오르빗은 opus-medium 에서 시작한다(low 는 일부만 대조·풀이한 일이 3번 있었음). 보고의 `대조 n/n · 직접 풀이 n/n` 이 모자라면 그 묶음을 다시 검수한다.
- 반영·큐 갱신은 `python3 tools/batch_ops.py apply <finished_at> <id>…`, 간격 LaTeX 정리는 `… fix <id>…`.
- 전사 뒤(오르빗 전) `python3 tools/check_figs.py <id>…` 를 돌린다. 밑그림은 선택지에서 잘려 그 아래 그림을 놓칠 수 있다(2026-12-25, 21문항). 걸린 문항은 원본 쪽에서 확인해 자른다. 오르빗에게도 원본 쪽에서 선택지 아래를 보게 한다.

## 8. 토큰 절감 규칙 (2026-12-25, 선생님 지시: 허가 없이 적용)

검수 기준(오르빗 원본 대조·직접 풀이·성취기준·그림 폭, PASS 만 반영)은 그대로 둔다. 줄이는 것은 호출 수와 읽는 양이다. 작업자 1회는 문항 수와 관계없이 약 10만 토큰이 든다.

1. 작은 묶음을 따로 부르지 않는다. 전사·오르빗은 15문항, 분류는 24문항을 채워 부른다(선택 8문항 시험 3개는 15+9 로 나눈다).
2. 시작 칸을 지킨다: 1–15번 전사 sonnet-low, 분류 opus-low. 그 밖은 medium. 오르빗은 opus-medium.
3. 작업자에게 파일 경로를 모두 적어 주고 다른 파일을 찾지 않게 한다. 그림은 한 번에 여러 장 읽게 한다.
4. 보고는 `PASS n · FIX 목록(번호와 이유) · 대조 n/n · 직접 풀이 n/n` 만 받는다. PASS 문항을 한 줄씩 적지 않는다.
5. 오르빗 전에 `tools/check_figs.py` 를 돌려 그림 누락을 먼저 잡는다(재검수 호출을 줄인다). 작은 재검수는 다음 오르빗 묶음에 합친다.
6. 예약 실행은 새 대화에서 시작한다. 할 일이 없으면 작업자를 부르지 않고 바로 끝낸다.
7. 분류자는 한 시험지 30문항(묶음 2개)을 한 번에 맡는다. 전사·오르빗의 15문항 한도는 그대로.
