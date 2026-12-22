"""후보 종목 하나를 분석해 영역별 점수(0~1)와 근거 문장을 만든다."""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

from . import config, data_sources, indicators, sentiment


@dataclass
class Recommendation:
    code: str
    name: str
    market: str
    marcap: float
    tech: dict
    scores: dict                   # 영역별 0~1
    penalty: float = 0.0
    reasons: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)      # 가중치 0인 영역의 사실(점수에는 미반영)
    news: list = field(default_factory=list)
    disclosures: list = field(default_factory=list)
    flow: dict = field(default_factory=dict)

    @property
    def points(self) -> dict:
        """영역별 점수. 역방향(음수 가중치) 영역은 (1 - 원점수)로 뒤집어 0~|가중치| 범위로 맞춘다.

        뒤집어도 순위는 '원점수 × 음수 가중치'와 같다(상수만 다름). 점수 합은 0~100.
        """
        return {k: (self.scores[k] if w >= 0 else 1 - self.scores[k]) * abs(w)
                for k, w in config.WEIGHTS.items()}

    @property
    def deduction(self) -> float:
        return self.penalty * config.PENALTY_SCALE

    @property
    def total(self) -> float:
        """총점 = 점수 합(points) − 감점 × PENALTY_SCALE. 감점이 크면 음수가 될 수 있다(0에서 자르지 않는다)."""
        return sum(self.points.values()) - self.deduction


# 역방향(음수 가중치) 영역의 설명: (강한 신호에 붙일 감점 사유, 신호가 거의 없을 때의 가점 사유)
REVERSE_NOTES = {
    "volume": ("급증 직후 되돌림 경향으로 감점", "거래량 급증 없음 (급등 추격 아님)"),
    "technical": ("단기 과열 신호로 감점", "단기 과열 신호 없음"),
    "flow": ("역방향 설정으로 감점", "수급 쏠림 없음"),
    "disclosure": ("역방향 설정으로 감점", "특이 공시 없음"),
    "news": ("역방향 설정으로 감점", "뉴스 쏠림 없음"),
}


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def fmt_krw(value: float) -> str:
    sign = "-" if value < 0 else ""
    v = abs(value)
    if v >= 1e12:
        return f"{sign}{v / 1e12:,.1f}조"
    if v >= 1e8:
        return f"{sign}{v / 1e8:,.0f}억"
    return f"{sign}{v / 1e4:,.0f}만"


# ── 영역별 점수 ────────────────────────────────────────────────

def score_volume(t: dict) -> tuple[float, list, list]:
    """평소보다 거래량이 얼마나 터졌는가. 하락하며 터진 거래량은 할인한다."""
    vr = t["vol_ratio"]
    if math.isnan(vr) or vr <= 1:
        return 0.0, [], []
    base = _clip(math.log(vr) / math.log(config.VOLUME_FULL_RATIO))   # VOLUME_FULL_RATIO배 이상이면 만점
    if t["change"] > 0:
        direction = 1.0
    elif t["change"] > config.VOLUME_DOWN_CHANGE:
        direction = config.VOLUME_FLAT_DISCOUNT
    else:
        direction = config.VOLUME_DOWN_DISCOUNT
    reasons, warnings = [], []
    if vr >= config.VOLUME_REASON_RATIO:
        tail = " (상승 동반)" if t["change"] > 0 else ""
        reasons.append(f"거래량 20일 평균 대비 {vr:.1f}배{tail}")
    if vr >= config.VOLUME_DROP_WARN_RATIO and t["change"] <= config.VOLUME_DOWN_CHANGE:
        warnings.append(f"하락({t['change']:+.1%}) 중 거래량 급증 — 매도 물량 출회 가능성")
    return base * direction, reasons, warnings


def _streak(values: list[float]) -> int:
    n = 0
    for v in values:
        if v <= 0:
            break
        n += 1
    return n


def score_flow(trend: list[dict], t: dict) -> tuple[float, list, list, dict]:
    """최근 N일 외국인·기관 순매수 금액이 같은 기간 거래대금에서 차지하는 비중."""
    recent = trend[:config.FLOW_DAYS]
    if not recent or t["recent_value"] <= 0:
        return config.FLOW_NEUTRAL, [], [], {}
    f_val = sum(d["foreign"] * d["close"] for d in recent)
    i_val = sum(d["institution"] * d["close"] for d in recent)
    ratio = (f_val + i_val) / t["recent_value"]
    score = (1 + math.tanh(ratio / config.FLOW_TANH_SCALE)) / 2

    f_streak = _streak([d["foreign"] for d in trend])
    i_streak = _streak([d["institution"] for d in trend])
    n = len(recent)
    reasons, warnings = [], []
    if f_val > 0 and i_val > 0:
        score += config.FLOW_BOTH_BONUS
        reasons.append(f"외국인·기관 {n}일 동반 순매수 (외 {fmt_krw(f_val)}, 기 {fmt_krw(i_val)})")
    elif f_val + i_val > 0:
        who = "외국인" if f_val > i_val else "기관"
        reasons.append(f"{who} 주도 {n}일 순매수 (합계 {fmt_krw(f_val + i_val)})")
    if f_streak >= config.FLOW_STREAK_DAYS:
        score += config.FLOW_STREAK_BONUS
        reasons.append(f"외국인 {f_streak}일 연속 순매수")
    if i_streak >= config.FLOW_STREAK_DAYS:
        score += config.FLOW_STREAK_BONUS
        reasons.append(f"기관 {i_streak}일 연속 순매수")
    if ratio < config.FLOW_SELL_WARN_RATIO:
        warnings.append(f"외국인·기관 {n}일 순매도 우위 ({fmt_krw(f_val + i_val)})")
    flow = {"foreign": f_val, "institution": i_val, "ratio": ratio,
            "foreign_streak": f_streak, "institution_streak": i_streak}
    return _clip(score), reasons, warnings, flow


def score_news(news: dict) -> tuple[float, list, list]:
    """뉴스 호재/악재 키워드와 관심도(기사 수)."""
    score = (config.NEWS_BASE + news["raw"] * config.NEWS_RAW_WEIGHT
             + min(news["count"], config.NEWS_BONUS_MAX_ARTICLES) * config.NEWS_ARTICLE_BONUS)
    reasons, warnings = [], []

    # 근거 문장에는 제목에 종목명이 들어간 기사만 쓴다 (시황 기사는 점수에만 반영)
    own = [n for n in news["items"] if n["relevant"]]
    good = sorted((n for n in own if n["score"] >= config.NEWS_REASON_SCORE), key=lambda n: -n["score"])
    bad = sorted((n for n in own if n["score"] <= -config.NEWS_REASON_SCORE), key=lambda n: n["score"])
    def line(n: dict) -> str:   # Claude 판단이면 이유를 덧붙인다
        return f"{n['title']} ({n['reason']})" if n.get("reason") else n["title"]

    for n in good[:config.NEWS_REASON_MAX]:
        reasons.append(f"호재 뉴스: {line(n)}")
    for n in bad[:config.NEWS_REASON_MAX]:
        warnings.append(f"악재 뉴스: {line(n)}")
    if news["count"] >= config.NEWS_BUZZ_COUNT:
        reasons.append(f"최근 {config.NEWS_DAYS}일 뉴스 {news['count']}건 (관심 집중)")
    return _clip(score), reasons, warnings


def score_disclosure(disc: dict) -> tuple[float, list, list, float]:
    """최근 공시 종류. 공시가 없으면 DISCLOSURE_NEUTRAL(중립). 반환 마지막 값은 강한 악재 공시 감점."""
    score = config.DISCLOSURE_NEUTRAL + disc["raw"] * config.DISCLOSURE_RAW_WEIGHT
    reasons, warnings = [], []
    penalty = 0.0
    for d in disc["items"]:
        if d["score"] > 0:
            reasons.append(f"공시: {d['title']}")
        elif d["score"] <= config.DISCLOSURE_SEVERE_SCORE:
            warnings.append(f"악재 공시: {d['title']}")
            penalty = config.PENALTY_NEGATIVE_DISCLOSURE
        elif d["score"] < 0:
            warnings.append(f"주의 공시: {d['title']}")
    return _clip(score), reasons, warnings, penalty


def score_technical(t: dict) -> tuple[float, list, list, float]:
    """추세 정렬·신고가 돌파·RSI. 반환 마지막 값은 과열 감점."""
    pts = 0.0
    reasons, warnings = [], []
    penalty = 0.0
    close = t["close"]

    points = config.TECH_POINTS
    if close > t["ma20"]:
        pts += points["above_ma20"]
    if t["ma5"] > t["ma20"]:
        pts += points["ma5_over_ma20"]
    if not math.isnan(t["ma60"]) and t["ma20"] > t["ma60"]:
        pts += points["ma20_over_ma60"]
    if close > t["ma20"] and t["ma5"] > t["ma20"] and (math.isnan(t["ma60"]) or t["ma20"] > t["ma60"]):
        reasons.append("이동평균 정배열 (5일 > 20일 > 60일)")

    if close >= t["high60"]:
        pts += points["breakout"]
        reasons.append("최근 60거래일 고가 돌파 (신고가)")
    elif close >= t["high60"] * config.TECH_NEAR_HIGH:
        pts += points["near_high"]
        reasons.append(f"60거래일 고가 {1 - config.TECH_NEAR_HIGH:.0%} 이내 근접")

    if t["change"] > 0 and t["close_pos"] >= config.TECH_STRONG_CLOSE_POS:
        pts += points["strong_close"]
        reasons.append("고가 부근 마감 (매수세 강함)")

    r = t["rsi"]
    if config.TECH_RSI_RISING <= r < config.TECH_RSI_HOT:
        pts += points["rsi_rising"]
    elif config.TECH_RSI_HOT <= r < config.TECH_RSI_OVERBOUGHT:
        pts += points["rsi_hot"]
    elif r >= config.TECH_RSI_OVERBOUGHT:
        warnings.append(f"RSI {r:.0f} 과매수 구간")
        penalty += config.PENALTY_RSI_OVERBOUGHT

    if t["limit_up"] or t["change"] >= config.LIMIT_UP_THRESHOLD:
        label = "상한가" if t["limit_up"] else "상한가 부근"
        warnings.append(f"당일 {t['change']:+.1%} 급등 ({label}) — 추격 매수 리스크")
        penalty += config.PENALTY_LIMIT_UP
    if not math.isnan(t["ret5"]) and t["ret5"] >= config.TECH_OVERHEAT_5D:
        warnings.append(f"5거래일 {t['ret5']:+.0%} 급등 — 단기 과열")
        penalty += config.PENALTY_OVERHEAT_5D

    return _clip(pts / config.TECH_POINTS_MAX), reasons, warnings, penalty


# ── 종목 분석 ──────────────────────────────────────────────────

def analyze(code: str, name: str, market: str, marcap: float, now: dt.datetime,
            kis=None, news_ai=None) -> Recommendation | None:
    """실시간 추천: 데이터를 받아와 evaluate()로 점수를 낸다.

    kis(한국투자증권 클라이언트)를 주면 오늘 일봉을 실시간 시세로 갱신하고 공식 등락률·상한가 여부를 쓴다.
    news_ai(Claude 뉴스 분석기)를 주면 뉴스 호재/악재를 키워드 대신 Claude가 문맥으로 판단한다.
    """
    daily = data_sources.fetch_daily(code, config.HISTORY_DAYS)
    if len(daily) < config.MIN_HISTORY_BARS:          # 신규 상장 등 데이터 부족
        return None
    quote = None
    if kis:
        try:
            quote = kis.quote(code)
        except Exception:      # 실시간 시세를 못 받으면 네이버 일봉만으로 분석
            quote = None
    live = bool(quote) and data_sources.apply_live_quote(daily, quote, now)
    progress = data_sources.session_progress(daily["date"].iloc[-1], now)
    t = indicators.compute(daily, progress, config.FLOW_DAYS)
    if live:
        t["change"], t["limit_up"] = quote["change"], quote["limit_up"]
        marcap = quote["marcap"] or marcap
    trend = data_sources.fetch_investor_trend(code)
    articles = data_sources.fetch_news(code, config.NEWS_COUNT)
    if news_ai:
        news = news_ai.analyze(code, name, articles, now, config.NEWS_DAYS)
    else:
        news = sentiment.analyze_news(articles, now, config.NEWS_DAYS, name)
    disc = sentiment.analyze_disclosures(data_sources.fetch_disclosures(code, config.DISCLOSURE_COUNT),
                                         now, config.DISCLOSURE_DAYS)
    return evaluate(code, name, market, marcap, t, trend, news, disc)


def evaluate(code: str, name: str, market: str, marcap: float,
             t: dict, trend: list, news: dict, disc: dict) -> Recommendation:
    """준비된 지표·수급·뉴스·공시로 점수를 계산한다. 실시간 추천과 백테스트가 함께 쓴다.

    trend는 기준일까지의 수급(최근 날짜가 먼저)만 담고 있어야 한다.
    """
    t = dict(t)
    t.setdefault("limit_up", False)
    if trend and trend[0]["date"] == t["date"]:       # 공식 등락률로 보정
        base = trend[0]["close"] - trend[0]["change_amount"]
        if base > 0:
            t["change"] = trend[0]["change_amount"] / base
        t["limit_up"] = trend[0]["limit_up"]

    s_vol, r_vol, w_vol = score_volume(t)
    s_flow, r_flow, w_flow, flow = score_flow(trend, t)
    s_news, r_news, w_news = score_news(news)
    s_disc, r_disc, w_disc, p_disc = score_disclosure(disc)
    s_tech, r_tech, w_tech, p_tech = score_technical(t)

    scores = {"volume": s_vol, "flow": s_flow, "news": s_news, "disclosure": s_disc, "technical": s_tech}
    found = {"volume": r_vol, "flow": r_flow, "news": r_news, "disclosure": r_disc, "technical": r_tech}
    reasons, reverse_warnings, notes = [], [], []
    for k, rs in found.items():
        w = config.WEIGHTS[k]
        if w > 0:
            reasons += rs
        elif w < 0:   # 역방향 영역: 신호가 거의 없으면 가점 사유, 강하면 감점 사유
            if scores[k] <= config.REVERSE_QUIET_SCORE:
                reasons.append(REVERSE_NOTES[k][1])
            else:
                reverse_warnings += [f"{r} → {REVERSE_NOTES[k][0]}" for r in rs]
        else:         # 가중치 0: 점수에 반영되지 않으므로 '참고'로만
            notes += rs

    news_sorted = sorted(news["items"], key=lambda n: (-abs(n["score"]), -n["datetime"].timestamp()))
    return Recommendation(
        code=code, name=name, market=market, marcap=marcap, tech=t,
        scores=scores,
        penalty=p_disc + p_tech,
        reasons=reasons,
        warnings=w_vol + w_flow + w_news + w_disc + w_tech + reverse_warnings,
        notes=notes,
        news=news_sorted[:5],
        disclosures=disc["items"][:5],
        flow=flow,
    )
