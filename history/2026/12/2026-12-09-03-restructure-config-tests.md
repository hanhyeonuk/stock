---
date: 2026-12-09
type: 리팩터링 (진입 규칙 경계 수정 포함)
scope: krstock/config.py, scoring.py, sentiment.py, indicators.py, backtest.py, __init__.py, main.py, backtest.py, tune.py, tests/, pytest 설정, 에이전트 알림 훅, CLAUDE.md. 전략 영향 없음 — 가중치·점수 로직은 그대로이고, 60·26일 백테스트 결과가 재정비 전과 바이트 단위로 같다. 진입 규칙 경계 수정(BUG-2)에 해당하는 경우는 실제 데이터에 0건.
---

# 코드 명세 준수 재정비(W1~W3): 점수·진입 수치를 config로 옮기고 테스트를 신설해 결과 동일성 확인

## 요청과 배경

- 사용자 요청: "변경된 구조와 서브에이전트를 바탕으로 결과물을 다시 만들어 달라."
- 이미 동작과 검증이 끝난 코드를 새로 쓰지 않았다. 대신 다음 순서로 진행했다.
  1. `CLAUDE.md` 명세에 맞게 재정비
  2. 테스트 신설
  3. 재정비 전후 결과가 같은지 증명
  4. 결과물 재생성
- 재정비 대상은 [2026-12-09-01-baseline-before-restructure.md](2026-12-09-01-baseline-before-restructure.md)의 "남은 일과 주의"에 있다. 작업 체계는 [2026-12-09-02-claude-md-agents-history.md](2026-12-09-02-claude-md-agents-history.md)에서 정했다.
- 코드 작업은 모두 서브에이전트가 했다(작성 `code-writer`, 검토 `code-reviewer`, 테스트 `test-writer`, 전략 검증 `backtest-analyst`). 메인 Claude는 조율, 문서 수정, 실행 확인만 했다.
- 이 기록은 사용자 요청 하나("재정비 결과물 다시 만들기")를 한 파일에 담고, 아래에서 단계별 절로 나눈다.

## 변경 내용

### 사전 점검 (메인 직접, 2026-12-09 14:46 장중)

- 장중 실시간 동작을 처음 확인했다(그전까지 미검증).
  - 한국투자증권 실시간 거래량 순위: 74종목, 거래량 합 약 3억 주
  - 오늘 봉이 한국투자증권 실시간 값으로 갱신됨. 예: SK하이닉스 거래량 1,658,049 → 1,661,906
  - 장 진행률 0.89로 거래량 환산
  - 실시간 리포트 `output/report_20261209_1447.html` 생성(`output/recommend_20261209_1447.csv`도 함께 생성됨)
- 에이전트 사용 알림 훅 추가
  - `.claude/settings.json`: PreToolUse 훅, matcher `Agent|Task`
  - `.claude/hooks/agent_notice.py`: `[Agent 사용] 이름 — 설명`을 표시
  - 새 세션부터 적용된다.

### W1 (code-writer): 하드코딩 수치를 config로 이동

- 점수 계산·진입 규칙에 하드코딩된 수치 47개를 `krstock/config.py`로 옮겼다.
  - 새 절: "영역 점수 계산 기준"(거래량·수급·뉴스·공시·추세·역방향), "진입 규칙"
  - 대상 위치:
    - `scoring.py`: `score_*` 함수와 `evaluate`
    - `sentiment.py`: `recency_weight`, `analyze_news`
    - `indicators.compute`: 장중 환산 지수 → `VOLUME_INTRADAY_EXPONENT`
    - `backtest`: `LIMIT_UP_GAP`
- `config.py`의 `WEIGHTS` 위 주석에서 이력 문장을 지웠다. 근거는 2026-12-09-01 기록을 참조하라고 적었다.
- `config.py`와 `krstock/__init__.py`에 `from __future__ import annotations`를 추가했다.

### W2 (code-writer): W1 리뷰 권장 사항 반영

- `sentiment.analyze_news`: `relevant`는 이제 종목명이 제목에 있는지(`named`)로 정한다. 전에는 `relevance == 1.0`으로 정했다.
- `scoring.score_flow`
  - 식을 `(1 + tanh) / 2`로 고쳐 썼다. 값은 전과 같다.
  - `FLOW_NEUTRAL`은 수급 데이터가 없을 때만 쓴다.
- `TECH_POINTS_MAX`를 배점 표에서 계산하게 했다.
- 화면 문구를 `고가 {1-TECH_NEAR_HIGH:.0%} 이내`로 바꿔 config 값을 따라가게 했다.
- docstring 안의 숫자를 상수 이름으로 바꾸고, config 주석을 정리했다.
- 상수 이름 변경
  - `NEWS_ARTICLE_CAP` → `NEWS_ARTICLE_SCORE_CAP`
  - `NEWS_ARTICLE_BONUS_CAP` → `NEWS_BONUS_MAX_ARTICLES`
- 왕복 비용을 `ROUND_TRIP_COST_PCT = 0.3`으로 config에 두고 세 곳의 기본값을 여기에 연결했다.
  - `backtest.py --cost`, `tune.py --cost`
  - `krstock.backtest.run(cost=ROUND_TRIP_COST_PCT / 100)`. `0.3 / 100 == 0.003` 확인
- 분석 기간 상수(`DISCLOSURE_COUNT`, `DISCLOSURE_DAYS`, `FLOW_DAYS`)를 "분석 기간" 절로 옮겼다.
- 상한가 체결 판정을 공개 함수로 분리했다: `krstock.backtest.is_fillable(entry, price, signal_close, tech)`.

### 테스트 신설 (test-writer)

- 추가 파일
  - `requirements-dev.txt`: pytest
  - `pytest.ini`: `network` 마커 테스트는 기본 실행에서 제외
  - `tests/conftest.py`: 비밀 파일·캐시·네트워크 격리
  - `tests/synth.py`: 합성 데이터 생성
  - `tests/test_backtest.py`, `test_indicators.py`, `test_scoring.py`, `test_sentiment.py`, `test_kis.py`, `test_data_sources.py`, `test_screener.py`
- 백테스트의 미래 데이터 차단 확인
  - 합성 시장으로 `run()`을 직접 돌렸다.
  - 일부러 미래 데이터를 새게 만든 변이 6종을 모두 검출했다.
- 첫 실행 결과: 167건 중 165건 통과. 실패 2건은 실제 버그였다.
  - **BUG-1**: 감점이 큰 종목은 총점이 음수가 된다(예: −13.2). 그런데 명세와 docstring에는 "0~100"으로 적혀 있었다.
    - 메인 결정: 동작은 유지한다. 0에서 자르면 순위가 바뀌므로 전략 변경이 된다.
    - 설명만 정정한다: 점수 합은 0~100이고, 총점은 감점 후 음수가 될 수 있다.
  - **BUG-2**: 시가 갭이 정확히 29.5%인 정수 가격(예: 25900 / 20000)을 부동소수 오차 때문에 체결 가능으로 잘못 판정했다.

### W3 (code-writer): 버그 수정과 남은 권장 사항

- BUG-2 수정: `is_fillable`의 시가 진입 판정을 비율 비교에서 가격 비교로 바꿨다: `price > 0 and price < signal_close * (1 + LIMIT_UP_GAP)`.
  - 정수 가격 150만 건을 전수 검사해 오판 0건
- BUG-1 정정: `Recommendation.points` docstring을 "점수 합은 0~100"으로 고쳤다. `total`에는 "감점이 크면 음수가 될 수 있다(0에서 자르지 않는다)"는 docstring을 추가했다.
- W2 리뷰에서 남은 권장 사항 반영
  - `is_fillable` docstring에 계약을 적음(NaN·0 이하 가격, 종가 진입 시 `tech` 사용)
  - `DISCLOSURE_*` 주석
  - `TECH_POINTS_MAX` 식 개선: 동시에 받을 수 없는 조건 중 작은 배점을 뺀다
  - 도움말 문구의 기본값을 config에서 가져옴: `main.py`·`backtest.py`의 `--pool`·`--min-value`, `tune.py`의 `--news-weight`
  - `tune.py --news-weight` 기본값을 `config.WEIGHTS["news"]`에 연결
  - `CLAUDE_MODEL` 주석
- test-writer의 후속 수정
  - 경계 테스트 하나가 옛 버그 동작을 기대하고 있었다. 이 테스트를 시가를 바꿔 가며 경계를 확인하는 구조로 바꿨다.
  - BUG-1 테스트를 메인 결정에 맞게 고쳤다.

### 문서 (메인 직접)

- `CLAUDE.md`
  - §1-3 신설: 에이전트 사용 표시
  - §4-2: `config.py`에 둘 전략 수치의 범위를 구체화. 예외 두 가지 명시: 지표 정의, API 운영 한도
  - §3-2 sentiment: 종목명 없는 기사 반영 비율을 `NEWS_UNNAMED_RELEVANCE`로 적고 `recency_weight()` 설명 추가
- 메인 Claude 메모리(저장소 밖): 대화는 한국어로 하고, 에이전트를 쓸 때 알림과 적용 문구를 표시한다.

### 결과물

- 추천 리포트: 최종 코드로 장 마감 후 생성, 한국투자증권 실시간 데이터, 59종목 분석
  - `output/report_20261209_1932.html`
  - `output/recommend_20261209_1932.csv`
- 백테스트 리포트
  - `output/backtest_20261202_open_60d.html` / `.csv`
  - `output/backtest_20261202_open_26d.html` / `.csv`
- 11-04 튜닝 재현용 캐시 백업: `%LOCALAPPDATA%\Temp\claude\s\276702642271\scratchpad\cache_backup_20261104\`
  - 임시 폴더라 지워질 수 있다.
- `output/`과 `cache/`는 `.gitignore` 대상이라 git 변경 목록에는 나오지 않는다. 위 파일들이 실제로 있는지는 직접 확인했다.

## 변경 파일

`git diff --stat` 기준으로 추적 중인 파일은 10개가 바뀌었다(+182 / −79). 새 파일(untracked)은 13개다.

| 파일 | 내용 |
|---|---|
| `krstock/config.py` | 수정. 새 절 "영역 점수 계산 기준"과 "진입 규칙"(`LIMIT_UP_GAP`, `VOLUME_INTRADAY_EXPONENT`, `ROUND_TRIP_COST_PCT`). 분석 기간 상수 이동, `WEIGHTS` 주석의 이력 제거, `from __future__` 추가 |
| `krstock/scoring.py` | 수정. `score_*` 함수의 수치를 config 상수로 교체, `score_flow` 식 정리, `points`·`total` docstring 정정(BUG-1) |
| `krstock/sentiment.py` | 수정. `recency_weight`와 `analyze_news`의 수치를 config 상수로 교체, `relevant`를 `named` 기준으로 |
| `krstock/indicators.py` | 수정. 장중 환산 지수를 `config.VOLUME_INTRADAY_EXPONENT`로 |
| `krstock/backtest.py` | 수정. 모듈 안 `LIMIT_UP_GAP` 제거, `is_fillable()` 신설(가격 비교, BUG-2), `run()` 비용 기본값을 config로 |
| `krstock/__init__.py` | 수정. `from __future__ import annotations` |
| `main.py` | 수정. `--pool`, `--min-value` 도움말의 기본값을 config에서 가져옴 |
| `backtest.py` | 수정. `--cost` 기본값을 `ROUND_TRIP_COST_PCT`로, 도움말의 기본값을 config에서 가져옴 |
| `tune.py` | 수정. `--cost`, `--news-weight` 기본값을 config에 연결 |
| `CLAUDE.md` | 수정. §1-3, §4-2, §3-2 sentiment |
| `.claude/settings.json` | 신규. 에이전트 알림 훅 등록 |
| `.claude/hooks/agent_notice.py` | 신규. 알림 출력 스크립트 |
| `pytest.ini` | 신규. 테스트 경로, `network` 마커 기본 제외 |
| `requirements-dev.txt` | 신규. `-r requirements.txt` + pytest |
| `tests/conftest.py`, `tests/synth.py` | 신규. 격리 픽스처와 합성 데이터 |
| `tests/test_backtest.py` 외 6개 | 신규. backtest, indicators, scoring, sentiment, kis, data_sources, screener 테스트 |

## 코드 리뷰 (code-reviewer)

- W1, W2, W3 모두 1라운드 만에 통과했다(차단 0).

| 라운드 | 판정 | 차단 | 권장 | 참고 | 처리 |
|---|---|---|---|---|---|
| W1 | 통과 | 0 | 7 | 5 | 권장 7건은 W2에서 반영 |
| W2 | 통과 | 0 | 3 | 6 | 남은 권장은 W3에서 반영 |
| W3 | 통과 | 0 | 0 | 6 | 참고 사항은 "남은 일과 주의"로 넘김 |

## 테스트와 검증

- **단위 비교**: 재정비 전후 함수 출력을 대조했다. 불일치는 모두 0건.
  - W1: 29,247건 비교. 상수 47개 감도 시험(상수를 바꾸면 결과가 바뀌는지)에서 47개 모두 검출
  - W2: 37,530건 비교
  - W3: 39,569건 비교
- **pytest** (`python -m pytest -q`)
  - 첫 실행: 167건 중 165 통과, 실패 2건(BUG-1, BUG-2)
  - 최종: 171 통과, 0 실패. `network` 마커 1건은 기본 실행에서 제외
  - 메인이 직접 다시 실행해 확인함
- **미래 데이터 차단**: 합성 시장에서 `run()`을 돌려, 미래 데이터를 새게 만든 변이 6종을 모두 검출
- **BUG-2 수정 확인**: 정수 가격 150만 건 전수 검사에서 오판 0건
- **장중 동작 확인**(사전 점검): 실시간 순위, 오늘 봉 갱신, 진행률 0.89 환산, 실시간 리포트 생성 모두 정상

## 전략 영향 (전략 변경일 때만, 아니면 "해당 없음")

가중치, 감점, 필터, 점수 식은 바뀌지 않았다. 진입 규칙 경계 수정(BUG-2)은 §4-3의 진입 규칙에 해당하므로 `backtest-analyst`가 검증했다.

### 동작 동일성

- 비교 대상: `main`(재정비 전)과 작업 트리. 같은 캐시를 사용했다.
- 조건: `python backtest.py --days 60`, 신호일 2026-09-04~12-02, 다음 날 시가 진입, 상위 10, 왕복 비용 0.3%
- 결과: 모두 바이트 단위로 같았다.
  - CSV 4,463행
  - HTML
  - 요약
  - `Recommendation` 전 필드
- W2와 W3 이후에도 60일·26일 CSV와 HTML이 바이트 단위로 같았다.
- BUG-2 경계(갭이 정확히 29.5%)에 해당하는 경우는 실제 데이터에 0건이었다(백테스트 행, 일봉 캐시 36만 쌍). 따라서 결과 영향은 없다.

### 진짜 표본 밖 성과 (현재 가중치)

- 기간: 2026-10-28~12-02, 26거래일. 현재 가중치를 정할 때 쓰지 않은 신호일이다.
- 조건: 다음 날 시가 진입, 상위 10, 왕복 비용 0.3%

| 지표 | 1일 | 3일 | 5일 |
|---|---|---|---|
| 거래당 평균 수익률(비용 차감) | −0.18% | −0.26% | −0.63% |
| 후보 평균 대비 | +0.54%p | +0.78%p | +0.44%p |
| 총점 IC (t) | +0.097 (2.4) | +0.104 (2.9) | +0.100 (2.9) |

- 거래량·추세의 역방향 효과: 학습, 검증, 표본 밖 세 기간 모두 부호가 같았다.
- 공시 IC는 1일 기준 +0.027(t 1.2)로 약해졌다.
- 누적 수익률
  - 전략 −6.2%, 후보 평균 −18.0%, 코스피 −5.7%, 코스닥 −3.0%
  - 전략 MDD −16.1%
  - 넘겨받은 보고에 누적 수익률의 보유기간 기준은 적혀 있지 않다.

### 판정

- 가중치를 유지한다. 재튜닝할 근거가 없다.
- 다만 절대 수익을 내는 전략인지는 확인되지 않았다.
- 한계
  - 26거래일, 하락장 한 국면만 봤다.
  - 생존 편향이 있다(현재 상장 종목 기준).
  - 뉴스가 반영되지 않았다.

### 부수 발견

- RSI(Wilder EWM)는 받아 온 일봉 길이에 따라 소수점 값이 달라진다.
- 그래서 임계값 근처에서는 실시간(130일 조회)과 백테스트의 점수가 다를 수 있다. 예: 1,897행 중 2행

## 남은 일과 주의

### 후속 작업 (리뷰 참고 사항 등)

- 경계 판정을 다른 `LIMIT_UP_GAP` 값으로 훑는 테스트 추가. 지금은 0.295에서만 보장된다.
- `tune.py --news-weight` 기본값의 타입을 float로 통일
- 음수 총점이 HTML에 "-3.0 / 100"처럼 보이는 표시 개선
- 기존 버그: `backtest.run()`에서 `rows`가 비면 `KeyError`가 나서 안내 문구까지 가지 못한다.
- 공시 기간 비교가 날짜가 아니라 시각 기준이다. 고치면 전략 변경이므로 별도 작업 지시서가 필요하다.
- RSI 값이 일봉 길이에 따라 달라져 실시간과 백테스트가 어긋날 수 있다.
- 커밋하지 않았다. 사용자가 요청할 때 한다.

### 사용자 승인 대기 중인 문서 수정 (자동 안전 검사에 막힘)

현재 명세와 코드가 서로 다르다. 직접 확인한 결과는 다음과 같다.

- `CLAUDE.md` §3-2 indicators(110행)
  - 현재: `progress ** 0.7`
  - 고칠 내용: `VOLUME_INTRADAY_EXPONENT` 상수 이름으로
- `CLAUDE.md` §3-2 scoring(121행)
  - 현재: "총점 … 범위 0~100"
  - 고칠 내용: BUG-1 결정에 맞춰 "점수 합 0~100, 총점은 음수 가능"으로
- `CLAUDE.md` §3-2 backtest
  - 현재: `is_fillable` 계약과 왕복 비용 기본값(`ROUND_TRIP_COST_PCT`)이 없음
- `.claude/agents/test-writer.md`(31행)
  - 현재: "총점 범위 0~100"
  - git 상태에서도 수정되지 않은 상태로 나온다.

### 넘겨받은 내용과 실제 변경의 차이

- 실제 변경 파일(`git status`, `git diff --stat`)은 넘겨받은 내용과 일치한다.
- 다음 두 가지만 덧붙인다.
  - 사전 점검 때 리포트 HTML 외에 `output/recommend_20261209_1447.csv`도 생성되어 있었다.
  - 메인 Claude 메모리 변경은 저장소 밖에 있어 git으로 확인할 수 없다.
- `git diff`가 10개 파일에 "LF will be replaced by CRLF" 경고를 냈다. 다만 diff 줄 수(+182 / −79)를 보면 파일 전체의 줄바꿈이 바뀐 것은 아니다.
- 캐시 백업은 임시 폴더에 있어 지워질 수 있다. 11-04 튜닝을 재현하려면 보관 위치를 옮겨야 한다.
