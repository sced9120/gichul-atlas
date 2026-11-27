# EBSi 기출 수학 내려받기

선생님 컴퓨터에서 `tools/download_ebsi.py` 를 한 번 실행하면 EBSi 의 수학 문제지(PDF)와 정답(이미지)이 `inbox/ebsi/<학년>/<연도>/` 에 쌓인다.
(클라우드 작업 공간에서는 EBSi 가 막혀 있어 직접 받을 수 없다.)

1. 파이썬 3.10 이상 확인: 터미널에서 `python3 --version`
2. 저장소 받기(처음 한 번): `git clone https://github.com/sced9120/gichul-atlas` 후 `cd gichul-atlas`
3. 목록만 확인: `python3 tools/download_ebsi.py --dry-run`
4. 내려받기: `python3 tools/download_ebsi.py`
5. 저장소에 올리기: `git add inbox/ebsi && git commit -m "EBSi 기출 추가" && git push`

옵션: `--from 2020 --to 2022`, `--grades 고3`, `--explanations`(해설 PDF 포함), `--cookie "..."`(로그인이 필요할 때).

## 자동 받기 (GitHub Actions, 2026-11-28~)

이제 위 과정을 손으로 하지 않아도 된다. `.github/workflows/download-ebsi.yml` 이 **매주 일요일 22:17(서울)** 에 `tools/ebsi_auto.py` 를 돌려
올해 시험과, `analysis-team/ebsi-backfill.json` 의 다음 묶음(고3 2024–2026 → 2023 → … → 2017)을 받아 inbox 이름 규칙(`YYMMGG.pdf`, `YYMMGG-1.pdf`, `YYMMGG_미적분.pdf`)으로 `inbox/` 에 넣는다.

- **처음 한 번 (선생님):** EBSi 에 로그인 → 개발자 도구 Network 탭 → `www.ebsi.co.kr` 요청의 `Cookie` 값을 복사 → GitHub 저장소 Settings → Secrets and variables → Actions → New repository secret, 이름 `EBSI_COOKIE`.
- **확인:** Actions 탭 → "EBSi 기출 자동 받기" → Run workflow (목록만 보기 켜짐) → 목록이 나오면 정상.
- **실패 메일이 오면:** 대개 쿠키 만료다. 위 방법으로 `EBSI_COOKIE` 값을 새로 넣는다.
