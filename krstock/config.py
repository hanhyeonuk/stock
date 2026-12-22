"""추천 로직의 기준값과 키워드 사전.

여기 값만 바꿔도 전략(필터, 가중치, 호재/악재 판단)을 조정할 수 있다.
"""
from __future__ import annotations

# ── 종목 필터 ────────────────────────────────────────────────
MARKETS = ("KOSPI", "KOSDAQ")
MIN_TRADING_VALUE = 3_000_000_000      # 직전 거래일 거래대금 30억 원 이상
MIN_MARKET_CAP = 50_000_000_000        # 시가총액 500억 원 이상
MIN_PRICE = 1_000                      # 동전주 제외
EXCLUDE_DEPTS = ("관리종목", "SPAC", "투자주의환기")
EXCLUDE_NAME_WORDS = ("스팩", "리츠")
CANDIDATE_POOL = 80                    # 상세 분석할 후보 종목 수

# ── 분석 기간 ────────────────────────────────────────────────
HISTORY_DAYS = 130       # 일봉 조회 기간(달력일, 약 90거래일)
MIN_HISTORY_BARS = 25    # 이보다 짧으면(신규 상장 등) 분석 제외
NEWS_COUNT = 30          # 종목별로 가져올 최신 뉴스 수
NEWS_DAYS = 3            # 이 기간 안의 뉴스만 점수에 반영
DISCLOSURE_COUNT = 20    # 종목별로 가져올 최신 공시 수
DISCLOSURE_DAYS = 7      # 이 기간(달력일) 안의 공시만 점수에 반영
FLOW_DAYS = 3            # 외국인·기관 순매수 합산 기간

# ── 뉴스 판단 방식 ─────────────────────────────────────────────
# "keyword": 키워드 사전 (무료, 기본)
# "auto"   : .env에 ANTHROPIC_API_KEY가 있으면 Claude, 없으면 키워드 (Claude는 사용량만큼 요금 발생)
# "claude" : 항상 Claude (키가 없으면 실행 중단)
NEWS_ANALYZER = "keyword"

# ── Claude 뉴스 분석 (NEWS_ANALYZER가 auto/claude일 때) ─────────────
CLAUDE_MODEL = "claude-opus-5-5"   # 비용을 줄이려면 "claude-haiku-5-5" (가격은 CLAUDE_PRICES 참고)
CLAUDE_EFFORT = "low"              # 분류 작업이라 낮은 사고 수준으로 충분
CLAUDE_MAX_ARTICLES = 20           # 종목당 한 번에 보내는 최대 기사 수
CLAUDE_PRICES = {                  # 100만 토큰당 달러 (입력, 출력) — 비용 추정용
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# ── 영역별 가중치 (절댓값 합계 100) ───────────────────────────
# 양수: 신호가 강할수록 가점 / 음수: 신호가 강할수록 감점(역방향) / 0: 점수 미반영, '참고'로만 표시
# 가중치는 tune.py의 IC 비례 방식으로 정했다. 근거는 history/2026/12/2026-12-09-01-baseline-before-restructure.md 참고.
WEIGHTS = {
    "volume": -41,     # 거래량 급증 (역방향: 급증할수록 감점)
    "flow": 0,         # 외국인·기관 수급
    "news": 10,        # 뉴스 호재 키워드 (과거 기사를 못 받아 백테스트로 검증 불가 → 작게)
    "disclosure": 35,  # 공시 종류
    "technical": -14,  # 추세·모멘텀 (역방향: 단기 과열일수록 감점)
}

# ── 감점 ─────────────────────────────────────────────────────
PENALTY_SCALE = 1.0                # 아래 감점 전체에 곱하는 배수
PENALTY_NEGATIVE_DISCLOSURE = 10   # 유상증자·CB 발행 등 강한 악재 공시
PENALTY_LIMIT_UP = 5               # 상한가 부근 급등 종목 추격 매수
LIMIT_UP_THRESHOLD = 0.25          # 당일 +25% 이상이면 상한가 부근으로 본다
MARKET_DROP_ALERT = -2.0           # 지수가 이 % 이하로 빠지면 시장 경고 표시
PENALTY_OVERHEAT_5D = 5            # 5거래일 수익률이 TECH_OVERHEAT_5D 이상인 급등
PENALTY_RSI_OVERBOUGHT = 3         # RSI가 TECH_RSI_OVERBOUGHT 이상

# ── 영역 점수 계산 기준 ──────────────────────────────────────────
# 거래량 (scoring.score_volume)
VOLUME_FULL_RATIO = 5              # 20일 평균 대비 이 배수 이상이면 만점 (log 분모)
VOLUME_DOWN_CHANGE = -0.02         # 당일 등락률이 이 값 이하면 하락으로 본다
VOLUME_FLAT_DISCOUNT = 0.6         # 보합(0 이하, 하락 기준 초과)일 때 점수에 곱하는 배수
VOLUME_DOWN_DISCOUNT = 0.3         # 하락일 때 점수에 곱하는 배수
VOLUME_REASON_RATIO = 1.5          # 이 배수 이상이면 근거 문장에 표시
VOLUME_DROP_WARN_RATIO = 2         # 하락 중 이 배수 이상 터지면 매도 물량 경고

# 수급 (scoring.score_flow)
FLOW_NEUTRAL = 0.5                 # 수급 데이터가 없을 때 점수(중립)
FLOW_TANH_SCALE = 0.08             # 순매수 금액 ÷ 거래대금을 이 값으로 나눠 tanh에 넣는다
FLOW_BOTH_BONUS = 0.1              # 외국인·기관 동반 순매수 가점
FLOW_STREAK_DAYS = 3               # 이 일수 이상 연속 순매수면 연속 가점
FLOW_STREAK_BONUS = 0.06           # 외국인·기관 각각의 연속 순매수 가점
FLOW_SELL_WARN_RATIO = -0.05       # 순매수 비중이 이 값 미만이면 순매도 우위 경고

# 뉴스 (scoring.score_news, sentiment.analyze_news·recency_weight)
NEWS_BASE = 0.3                    # 뉴스 점수 기본값
NEWS_RAW_WEIGHT = 0.06             # 호재/악재 원점수 1당 가감
NEWS_ARTICLE_BONUS = 0.01          # 기사 1건당 관심도 가점
NEWS_BONUS_MAX_ARTICLES = 10       # 관심도 가점을 주는 기사 수 상한
NEWS_BUZZ_COUNT = 8                # 기사가 이 건수 이상이면 '관심 집중' 근거 표시
NEWS_REASON_SCORE = 2              # 기사 점수가 +이 값 이상이면 호재, -이 값 이하면 악재 근거
NEWS_REASON_MAX = 2                # 호재·악재 근거로 각각 보여줄 최대 기사 수
NEWS_ARTICLE_SCORE_CAP = 4.0       # 기사당 점수 상한(절댓값). 한 기사가 독주하지 않게
NEWS_BODY_WEIGHT = 0.3             # 본문 키워드 점수 반영 비율(제목은 그대로)
NEWS_UNNAMED_RELEVANCE = 0.5       # 제목에 종목명이 없는 기사(시황·테마) 반영 비율
NEWS_FRESH_HOURS = 24              # 이 시간 이내 기사는 그대로 반영
NEWS_RECENT_HOURS = 48             # 이 시간 이내 기사는 NEWS_RECENT_WEIGHT만큼 반영
NEWS_RECENT_WEIGHT = 0.6           # NEWS_FRESH_HOURS 초과 NEWS_RECENT_HOURS 이하 기사 반영 비율
NEWS_OLD_WEIGHT = 0.3              # NEWS_RECENT_HOURS를 넘은 기사 반영 비율

# 공시 (scoring.score_disclosure)
DISCLOSURE_NEUTRAL = 0.5           # 공시가 없을 때 점수(중립)
DISCLOSURE_RAW_WEIGHT = 0.1        # 공시 원점수 1당 가감
DISCLOSURE_SEVERE_SCORE = -3       # 공시 점수가 이 값 이하면 강한 악재(경고 + 감점)

# 추세·모멘텀 (scoring.score_technical)
TECH_POINTS = {                    # 조건별 배점
    "above_ma20": 5,               # 종가 > 20일선
    "ma5_over_ma20": 3,            # 5일선 > 20일선
    "ma20_over_ma60": 3,           # 20일선 > 60일선
    "breakout": 6,                 # 60거래일 고가 돌파
    "near_high": 3,                # 60거래일 고가 근접
    "strong_close": 3,             # 상승 + 고가 부근 마감
    "rsi_rising": 5,               # RSI 상승 구간 (TECH_RSI_RISING 이상 TECH_RSI_HOT 미만)
    "rsi_hot": 2,                  # RSI 과열 직전 (TECH_RSI_HOT 이상 TECH_RSI_OVERBOUGHT 미만)
}
# 배점 합계 최대 (0~1 정규화 분모). 전체 합에서 동시에 받을 수 없는 조건(돌파·근접, RSI 두 구간)의 작은 쪽을 뺀다
TECH_POINTS_MAX = (sum(TECH_POINTS.values())
                   - min(TECH_POINTS["breakout"], TECH_POINTS["near_high"])
                   - min(TECH_POINTS["rsi_rising"], TECH_POINTS["rsi_hot"]))
TECH_NEAR_HIGH = 0.97              # 종가가 60거래일 고가의 이 비율 이상이면 근접
TECH_STRONG_CLOSE_POS = 0.7        # 당일 고저 범위에서 종가 위치가 이 값 이상이면 고가 부근 마감
TECH_RSI_RISING = 50               # RSI 상승 구간 하한
TECH_RSI_HOT = 70                  # RSI 과열 직전 구간 하한
TECH_RSI_OVERBOUGHT = 80           # RSI 이 값 이상이면 과매수 경고 + 감점
TECH_OVERHEAT_5D = 0.4             # 5거래일 수익률이 이 값 이상이면 단기 과열 경고 + 감점

# 역방향 영역 (scoring.evaluate)
REVERSE_QUIET_SCORE = 0.2          # 역방향 영역 원점수가 이 값 이하면 '신호 거의 없음'으로 가점 사유 표시

# ── 진입 규칙 ────────────────────────────────────────────────
LIMIT_UP_GAP = 0.295               # 백테스트: 이 이상 갭(시가 진입) 또는 등락(종가 진입)이면 상한가로 체결 불가
VOLUME_INTRADAY_EXPONENT = 0.7     # 장중 거래량 환산: 진행률 ** 이 지수로 나눈다 (장 초반 쏠림 완화)
ROUND_TRIP_COST_PCT = 0.3          # 왕복 거래비용 % (수수료+세금+슬리피지), 백테스트·튜닝 기본값

# ── 뉴스 키워드 사전 (제목 기준, 긴 키워드가 우선 매칭) ──────────
NEWS_LEXICON = {
    # 강한 호재
    "수주": 3, "공급계약": 3, "단일판매": 3, "사상 최대": 3, "역대 최대": 3, "최대 실적": 3,
    "어닝 서프라이즈": 3, "깜짝 실적": 3, "흑자전환": 3, "흑자 전환": 3, "턴어라운드": 2,
    "자사주 매입": 3, "자사주 소각": 3, "자기주식 취득": 3, "무상증자": 3,
    "fda 승인": 3, "품목허가": 3, "기술이전": 3, "기술수출": 3, "임상 성공": 3, "독점 공급": 3,
    # 호재
    "목표가 상향": 2, "목표주가 상향": 2, "투자의견 상향": 2, "실적 개선": 2, "호실적": 2,
    "적자 축소": 2, "적자폭 축소": 2, "신고가": 2, "상한가": 2, "배당 확대": 2, "특허": 2,
    "양산": 2, "계약 체결": 2, "mou": 2, "업무협약": 2, "파트너십": 2, "수혜": 2, "최대 수혜": 3,
    # 약한 호재
    "급등": 1, "강세": 1, "상승": 1, "반등": 1, "돌파": 1, "기대감": 1, "성장": 1, "호조": 1,
    "확대": 1, "러브콜": 1, "주목": 1, "순매수": 1, "매수": 1,
    # 강한 악재
    "유상증자": -3, "횡령": -3, "배임": -3, "상장폐지": -3, "거래정지": -3, "관리종목": -3,
    "의견거절": -3, "감사의견 거절": -3, "분식회계": -3, "압수수색": -3, "불성실공시": -3,
    "임상 실패": -3, "무상감자": -3, "유상감자": -2, "파산": -3, "회생절차": -3, "부도": -3,
    "적자전환": -3, "적자 전환": -3, "어닝 쇼크": -3, "어닝쇼크": -3,
    "전환사채": -2, "신주인수권부사채": -2, "리콜": -2,
    # 악재
    "목표가 하향": -2, "목표주가 하향": -2, "투자의견 하향": -2, "실적 부진": -2, "소송": -2,
    "제재": -2, "과징금": -2, "영업정지": -2, "하한가": -2, "급락": -2, "블록딜": -2,
    "오버행": -2, "보호예수 해제": -2, "의무보유 해제": -2, "대량 매도": -2, "공매도": -1,
    # 약한 악재
    "하락": -1, "약세": -1, "우려": -1, "부진": -1, "감소": -1, "순매도": -1, "매도": -1,
    "둔화": -1, "경고": -1, "리스크": -1, "쇼크": -1, "적자": -1,
}

# ── 공시 제목 사전 (공백·가운뎃점 제거 후 매칭) ────────────────
DISCLOSURE_LEXICON = {
    "단일판매공급계약체결": 3, "공급계약체결": 3,
    "단일판매공급계약해지": -3, "공급계약해지": -3,
    "자기주식취득결정": 3, "자기주식취득신탁계약체결": 2, "주식소각결정": 3, "자기주식소각": 3,
    "자기주식처분결정": -1,
    "무상증자결정": 3, "현금현물배당결정": 1,
    "신규시설투자": 1, "특허권취득": 1, "기술이전계약": 3, "품목허가": 2, "임상시험계획승인": 1,
    "타법인주식및출자증권취득결정": 1,
    "유상증자결정": -3, "유무상증자결정": -2,
    "전환사채권발행결정": -3, "신주인수권부사채권발행결정": -3, "교환사채권발행결정": -2,
    "감자결정": -3, "소송등의제기": -2, "횡령배임": -4,
    "불성실공시법인지정": -3, "관리종목지정": -4, "상장적격성실질심사": -4,
    "매매거래정지": -3, "투자위험종목지정": -3, "투자경고종목지정": -2,
    "투자주의종목지정": -1, "단기과열종목지정": -1, "최대주주변경": -1,
    "회생절차개시신청": -4, "부도발생": -4,
}
