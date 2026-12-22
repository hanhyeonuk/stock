# 국내 주식 추천 스크리너 — 코드 명세

이 파일은 **코드 명세서**입니다. 무엇을 어떤 규칙으로 만들어야 하는지 정의합니다.

- 코드를 담지 않습니다. 필요한 곳에는 함수 이름과 입출력 계약만 적습니다.
- 변경 이력을 적지 않습니다. 무엇이 언제 왜 바뀌었는지는 `history/`에 파일로 남깁니다(규칙: `history/README.md`).
- 명세 자체가 바뀌면(모듈 추가, 계약 변경, 규칙 변경) 해당 절을 **현재 상태로** 고쳐 씁니다. "~로 바꿈" 같은 이력 문장은 쓰지 않습니다.

---

## 1. 작업 방식

메인 Claude는 **조율자**입니다. 프로덕션 코드(`*.py`, `*.bat`, `requirements*.txt`)를 직접 작성하거나 고치지 않습니다.

### 1-1. 순서

1. **작업 지시서 작성**: 요청을 이 명세와 대조해 목표, 바꿀 파일, 지켜야 할 계약과 불변 조건(§4), 완료 조건, 검증 방법을 적는다.
2. **구현 지시**: `code-writer`에게 작업 지시서를 넘긴다.
3. **검토 지시**: 구현이 끝나면 `code-reviewer`에게 작업 지시서와 변경 파일 목록을 넘긴다.
4. **검토 결과 재확인**: 메인은 검토 결과를 그대로 전달하지 않는다. 지적된 코드를 직접 읽어 사실인지 확인하고, 오탐은 빼고, 항목마다 **문제점 → 해결 방안**으로 정리해 `code-writer`에게 다시 지시한다.
5. **반복**: `차단` 등급이 0건이 될 때까지 3~4를 반복한다. 3회를 넘기면 멈추고 남은 문제와 선택지를 사용자에게 보고한다.
6. **테스트**: 동작이 바뀌는 변경은 `test-writer`에게 테스트 작성과 실행을 맡긴다. 테스트가 찾은 버그는 4와 같은 방식으로 `code-writer`에게 돌려보낸다.
7. **전략 검증**: 전략 변경(§4-3)은 `backtest-analyst`에게 영향 검증을 맡긴다.
8. **기록**: `history-recorder`에게 작업 요약, 검토·테스트·검증 결과를 넘겨 변경 기록을 남긴다.
9. **보고**: 사용자에게 결과를 보고한다. 커밋·푸시는 사용자가 요청할 때만 한다.

메인이 직접 해도 되는 일: 이 파일·`README.md`·`docs/` 같은 문서 수정, 파일 읽기와 검색, 실행 결과 확인.

### 1-2. 서브에이전트 (`.claude/agents/`)

| 에이전트 | 맡는 일 | 도구 |
|---|---|---|
| `code-writer` | 작업 지시서대로 코드 작성·수정, 컴파일 확인 | 읽기·쓰기·실행 |
| `code-reviewer` | 정확성·명세 준수·보안·성능·가독성 검토, 문제점과 해결 방안 제시 | 읽기 전용 |
| `test-writer` | `tests/`에 pytest 단위·통합 테스트 작성과 실행 | 읽기·쓰기·실행 |
| `backtest-analyst` | `backtest.py`·`tune.py` 실행, 전략 변경 영향 분석 | 읽기·실행 |
| `history-recorder` | `history/`에 변경 기록 파일 작성 | 읽기·쓰기·git 조회 |

모든 에이전트는 응답 마지막 줄에 `[Agent: 에이전트이름 적용됨]`을 출력한다. 이 줄이 없으면 지침이 적용되지 않은 것으로 보고 다시 위임한다.

### 1-3. 에이전트 사용 표시

- 에이전트를 부를 때: `.claude/settings.json`의 훅(`.claude/hooks/agent_notice.py`)이 `[Agent 사용] 이름 — 작업 설명`을 자동으로 띄운다.
- 결과를 받았을 때: 메인은 어떤 에이전트가 무엇을 했는지 사용자에게 알리고, 에이전트가 출력한 `[Agent: 이름 적용됨]` 줄을 그대로 보여 준다.
- 에이전트 없이 메인이 직접 한 일(문서 수정, 실행 확인)은 그렇다고 밝힌다.

---

## 2. 프로젝트 개요

- **목적**: 코스피·코스닥 종목을 공시·뉴스·거래량·추세로 점수화해 추천한다. 시세 조회 전용이며 주문 기능은 없다. 결과는 투자 권유가 아니다.
- **환경**: Windows, Python 3.9.13. 의존성은 `requirements.txt`(pandas, requests, finance-datareader, anthropic).
- **진입점**

| 명령 | 하는 일 |
|---|---|
| `python main.py` (`run.bat`) | 추천 1회. 결과는 `output/`의 HTML·CSV |
| `python main.py --watch N` (`watch.bat`) | 장중 N분마다 갱신, 15:30 이후 종료. `output/report_live.html` 덮어씀 |
| `python backtest.py` (`backtest.bat`) | 과거 신호일마다 추천을 재현해 수익률·IC 측정 |
| `python tune.py` | 학습 기간으로 가중치를 정하고 검증 기간으로 평가, 추천 설정 출력 |

- **비밀 정보**: `.env`(`KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ENV`, `ANTHROPIC_API_KEY`)와 `.kis_token.json`. 둘 다 git에서 제외한다.

---

## 3. 구조와 모듈 계약

```
main.py · backtest.py · tune.py      실행 진입점 (인자 해석, 흐름 조립, 출력 위치)
krstock/
  config.py        전략 수치·필터·키워드·모델명 (코드에 숫자 하드코딩 금지, 전부 여기)
  envfile.py       .env 읽기 (환경 변수가 우선)
  data_sources.py  네이버·FinanceDataReader 수집, 실시간 시세 반영
  kis.py           한국투자증권 클라이언트 (토큰, 호출 제한, 현재가, 거래량 순위)
  news_ai.py       선택 기능: Claude 뉴스 판단 (기본 꺼짐)
  indicators.py    일봉 → 지표
  sentiment.py     공시·뉴스 키워드 판별
  screener.py      필터와 후보 선정
  scoring.py       영역별 점수, 가중치, 감점 → Recommendation
  report.py        추천 결과 출력
  backtest.py      백테스트 엔진과 집계
  backtest_report.py  백테스트 결과 출력
  tuning.py        가중치 재계산, IC 비례 가중치, 격자 탐색
```

### 3-1. 추천 흐름

종목 목록(`load_universe_kis` → 실패·장 시작 전이면 `load_universe`) → `static_filter` → `liquidity_filter` → `candidate_pool`(기본 80) → 종목별 병렬 분석(스레드 6개) → 총점 내림차순 → 상위 N개 출력.

종목별 분석 `scoring.analyze()`: `fetch_daily` → (KIS가 있으면 `quote` + `apply_live_quote`) → `indicators.compute` → `fetch_investor_trend` → 뉴스(`sentiment.analyze_news` 또는 `NewsAnalyzer.analyze`) → 공시(`sentiment.analyze_disclosures`) → `evaluate()`.

### 3-2. 모듈 계약

**네트워크 접근은 `data_sources.py`, `kis.py`, `news_ai.py`에만 둔다.**

- `data_sources`
  - `fetch_daily(code, days, end=None)` → DataFrame `[date, open, high, low, close, volume, foreign_ratio]`, 오래된 날짜부터, 거래량 0인 행 제외.
  - `fetch_investor_trend(code, days=10, before=None)` → `[{date, foreign, institution, individual, close, change_amount, limit_up}]`, 최근 날짜부터. 한 번에 최대 60일.
  - `fetch_news(code, count)` → `[{title, body, office, datetime(KST), url}]`, 제목 중복 제거.
  - `fetch_disclosures(code, count, page=1)` → `[{title, datetime}]`. 시각은 일괄 처리 시각이라 **날짜만 신뢰**.
  - `load_universe()` / `load_universe_kis(client)` → `UNIVERSE_COLUMNS` 형식 DataFrame.
  - `apply_live_quote(daily, quote, now)` → 오늘 봉 갱신·추가 여부. 주말, 09:00 이전, 시고저종이 마지막 봉과 같으면 건드리지 않는다.
- `kis.KisClient`
  - `from_env()`: 키가 없으면 `None`.
  - `access_token()`: 메모리 → `.kis_token.json` → 새 발급 순. 만료 10분 전에 갱신. 서버가 거부하면 그 토큰만 버리고 재시도. 발급 제한이면 61초 대기. 동시 요청에도 발급은 1회.
  - `get()`: 초당 실전 15건·모의 2건 이하로 호출.
  - `quote(code)`, `volume_rank(sort)`: 시세 조회 TR만 쓴다.
- `indicators`
  - `frame(df, flow_days)` → 날짜별 지표 표. 각 행은 그 날짜까지의 데이터만 쓴다.
  - `compute(df, progress, flow_days)` = `frame()`의 마지막 행 + 장중 거래량 환산(`progress ** 0.7`).
- `sentiment`
  - `match_terms(text, terms)`: 긴 키워드 우선, 겹치는 구간은 한 번만 센다.
  - `analyze_news(...)`, `analyze_disclosures(...)` → `{raw, count, items}` / `{raw, items}`. 제목에 종목명이 없는 기사는 `NEWS_UNNAMED_RELEVANCE`배, 기사 시점에 따라 `recency_weight()`를 곱한다.
- `news_ai.NewsAnalyzer` (선택)
  - `analyze()`는 `sentiment.analyze_news()`와 같은 모양을 돌려준다. 호출이 실패하면 그 종목만 키워드 방식으로 대체한다. 판단은 `cache/news_claude.json`에 7일 보관한다.
- `screener`
  - `candidate_pool(df, size)`: 거래대금 상위 절반 + 회전율(거래대금 ÷ 시가총액) 상위 절반.
- `scoring`
  - `evaluate(code, name, market, marcap, t, trend, news, disc)` → `Recommendation`. **네트워크를 쓰지 않는 순수 함수**이며 실시간과 백테스트가 함께 쓴다.
  - 영역 원점수는 0~1(`volume`, `flow`, `news`, `disclosure`, `technical`).
  - `Recommendation.points`: 양수 가중치는 `s × w`, 음수 가중치는 `(1 − s) × |w|`. 총점 = 점수 합 − 감점 × `PENALTY_SCALE`, 범위 0~100.
  - 가중치 0인 영역의 근거는 `notes`(참고), 음수 영역에서 신호가 강하면 `warnings`로 보낸다.
- `backtest`
  - `run(...)` → `BacktestResult(rows, index, calendar, signal_dates, params)`. `rows`에는 영역 원점수 `s_*`와 보유기간별 수익률 `ret_h`가 들어 있다.
  - 오래 걸리는 수집 결과는 `cache/`에 날짜별 pickle로 저장하고, 다른 날짜의 캐시는 지운다.
- `tuning`
  - `ic_weights(ic, holds, news_weight)`: 보유기간 평균 |t| ≥ 2인 영역만 IC 크기에 비례해 배분한다. 절댓값 합이 `100 − 뉴스 가중치`가 되게 나눠, 뉴스를 포함한 합계가 100이 된다.

---

## 4. 불변 조건 (모든 변경이 지켜야 함)

### 4-1. 정합성

- 실시간 추천과 백테스트는 같은 `scoring.evaluate()`로 점수를 낸다. 한쪽에만 있는 점수 로직을 만들지 않는다.
- 백테스트는 신호일 D까지의 데이터만 쓴다.
  - 지표: D 행
  - 수급: `date ≤ D`
  - 공시: 날짜 ≤ D (시각 무시)
- 진입은 D+1 시가(`--entry close`면 D 종가), 청산은 D+h 종가다. 왕복 비용을 빼고, 상한가로 살 수 없는 경우는 제외한다.
- 지표 계산을 바꾸면 `frame()`의 마지막 행과 `compute()`가 같은 값을 내야 한다.

### 4-2. 설정과 비밀 정보

- 전략 수치는 `config.py`에만 둔다. 전략 수치란 다음을 말한다.
  - 가중치, 필터, 감점, 분석 기간, 키워드 사전, 모델명
  - 점수 계산 기준: 임계값, 배점, 할인율, 정규화 분모, 뉴스 최신성·관련성 가중치
  - 진입 규칙: 상한가 갭 기준, 장중 거래량 환산 지수
- 예외 1: 지표 정의(이동평균 5·20·60일, RSI 14일, 거래량 평균 20일)는 이름에 기간이 드러나므로 `indicators.py`에 둔다.
- 예외 2: API 운영 한도(초당 호출 수, 재시도 횟수, 토큰 갱신 여유)는 해당 모듈의 상수로 둔다.
- 비밀 정보는 `.env`에서만 읽는다. 화면 출력, 로그, 파일, 커밋 어디에도 값을 남기지 않는다.

### 4-3. 전략 변경 (`backtest-analyst` 검증 필수)

- 다음은 전략 변경이다: `WEIGHTS`, `PENALTY_*`, 필터 기준, `score_*` 함수, 후보 선정 규칙, 진입·청산 규칙.
- 가중치는 `tune.py`의 **학습 기간 결과로만** 정한다. 검증 기간 결과를 보고 고르지 않는다.
- 변경 근거(기간, 수치)는 history 기록에 남긴다. 코드 주석에 이력을 쓰지 않는다.

### 4-4. 외부 API

- 데이터 소스 하나가 실패해도 전체 실행이 멈추지 않는다. 한국투자증권 실패 시 네이버·FinanceDataReader로, Claude 실패 시 키워드 방식으로 대체한다.
- 장 시작 전(실시간 순위 거래량 합계 0)에는 전일 데이터로 후보를 고른다.
- 한국투자증권은 시세 조회 API만 쓴다. 주문·잔고 API를 추가하지 않는다.
- Claude 뉴스 분석은 기본 꺼짐(`NEWS_ANALYZER = "keyword"`)을 유지한다. 유료이므로 기본값을 켜는 쪽으로 바꾸지 않는다.

### 4-5. 호환성과 출력

- Python 3.9에서 돌아가야 한다: 모듈 첫 줄에 `from __future__ import annotations`, `match` 문과 런타임 `X | Y` 타입 표현 금지.
- 사용자에게 보이는 문구는 한국어다. 리포트의 투자 권유 아님 고지를 유지한다.

---

## 5. 코딩 규약

- 주변 코드의 스타일, 이름, 주석 밀도를 따른다. 모듈 docstring은 한국어로 "무엇을, 왜"를 적는다.
- 새 의존성은 `requirements.txt`에 추가하고 이 명세 §2를 갱신한다. 테스트 전용 의존성은 `requirements-dev.txt`에 둔다.
- 캐시는 `cache/`, 실행 결과는 `output/`에 두며 둘 다 git에서 제외한다.
- pickle 캐시는 이 프로그램이 만든 파일만 읽는다.
- HTML 리포트에 넣는 외부 텍스트(종목명, 뉴스 제목 등)는 반드시 이스케이프한다.

---

## 6. 검증 방법

| 목적 | 명령 | 비고 |
|---|---|---|
| 문법 | `python -m py_compile main.py backtest.py tune.py krstock/*.py` | 모든 변경 후 |
| 테스트 | `python -m pytest -q` | 네트워크 테스트는 `-m network`로만 실행 |
| 동작 | `python main.py --top 3 --no-html` | 네트워크 필요 |
| 전략 | `python backtest.py --days 60`, `python tune.py` | 첫 실행 수 분, 같은 날은 `cache/` 재사용 |

---

## 7. 변경 기록

- 모든 작업이 끝나면 `history-recorder`가 `history/YYYY/MM/YYYY-MM-DD-NN-주제.md`를 만든다. 형식은 `history/README.md`, 양식은 `history/_template.md`를 따른다.
- 이 파일에는 변경 이력을 쓰지 않는다.
