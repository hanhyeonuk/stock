"""scoring.evaluate(): 가중치 뒤집기, 점수 합 범위·총점 계산, 감점, 근거 문장 분류(reasons/warnings/notes)."""
from __future__ import annotations

import datetime as dt
import math

import pytest

from krstock import config, scoring, sentiment

from synth import KST, disclosure, quiet_tech

# 양수·음수·0 가중치를 모두 가진 시험용 가중치 (절댓값 합 100)
MIXED_WEIGHTS = {"volume": -30, "flow": 0, "news": 20, "disclosure": 30, "technical": -20}
NOW = dt.datetime(2026, 12, 8, 20, 0, tzinfo=KST)


@pytest.fixture
def mixed_weights(monkeypatch):
    monkeypatch.setattr(config, "WEIGHTS", dict(MIXED_WEIGHTS))
    return MIXED_WEIGHTS


def _evaluate(t, trend=None, news=None, disc=None):
    news = news or {"raw": 0.0, "count": 0, "items": []}
    disc = disc or {"raw": 0.0, "items": []}
    return scoring.evaluate("000010", "테스트전자", "KOSPI", 1e11, t, trend or [], news, disc)


def _hot_tech() -> dict:
    """거래량·추세 원점수 1.0 (감점 없음)."""
    t = quiet_tech()
    t.update(vol_ratio=float(config.VOLUME_FULL_RATIO), change=0.05, close=13_000.0,
             ma5=12_500.0, ma20=12_000.0, ma60=11_000.0, high60=12_900.0, close_pos=0.9,
             rsi=(config.TECH_RSI_RISING + config.TECH_RSI_HOT) / 2)
    return t


def _severe_disc() -> dict:
    return sentiment.analyze_disclosures([disclosure("유상증자결정", NOW)], NOW, config.DISCLOSURE_DAYS)


def _bad_news() -> dict:
    return {"raw": -100.0, "count": 0, "items": []}


def _max_penalty_tech() -> dict:
    t = _hot_tech()
    t.update(rsi=float(config.TECH_RSI_OVERBOUGHT), limit_up=True, change=0.30, ret5=config.TECH_OVERHEAT_5D)
    return t


def _flow_trend(t: dict) -> list:
    """외국인·기관이 3일 연속 크게 순매수한 수급 (t보다 하루 전 날짜까지, 공식 등락률 보정이 일어나지 않게)."""
    base = t["date"] - dt.timedelta(days=1)
    return [{"date": base - dt.timedelta(days=i), "foreign": 300_000.0, "institution": 200_000.0,
             "individual": -500_000.0, "close": 10_000.0, "change_amount": 0.0, "limit_up": False}
            for i in range(config.FLOW_STREAK_DAYS + 1)]


# ── 설정 불변 조건 ─────────────────────────────────────────────

def test_config_weights_abs_sum_is_100():
    assert sum(abs(w) for w in config.WEIGHTS.values()) == 100


def test_reverse_notes_cover_every_weighted_area():
    assert set(scoring.REVERSE_NOTES) == set(config.WEIGHTS)


# ── points / total ────────────────────────────────────────────

def _rec_with_scores(scores: dict, penalty: float = 0.0) -> scoring.Recommendation:
    return scoring.Recommendation("000010", "테스트전자", "KOSPI", 1e11, tech={}, scores=scores, penalty=penalty)


SCORES = {"volume": 0.25, "flow": 0.9, "news": 0.4, "disclosure": 0.7, "technical": 0.6}


def test_points_positive_weight_is_score_times_weight(mixed_weights):
    rec = _rec_with_scores(SCORES)
    assert rec.points["news"] == pytest.approx(SCORES["news"] * MIXED_WEIGHTS["news"])
    assert rec.points["disclosure"] == pytest.approx(SCORES["disclosure"] * MIXED_WEIGHTS["disclosure"])


def test_points_negative_weight_is_inverted_score_times_abs_weight(mixed_weights):
    rec = _rec_with_scores(SCORES)
    assert rec.points["volume"] == pytest.approx((1 - SCORES["volume"]) * abs(MIXED_WEIGHTS["volume"]))
    assert rec.points["technical"] == pytest.approx((1 - SCORES["technical"]) * abs(MIXED_WEIGHTS["technical"]))


def test_points_zero_weight_area_contributes_nothing(mixed_weights):
    assert _rec_with_scores(SCORES).points["flow"] == 0


def test_total_is_points_sum_without_penalty(mixed_weights):
    rec = _rec_with_scores(SCORES)
    assert rec.total == pytest.approx(sum(rec.points.values()))


def test_total_subtracts_penalty_times_penalty_scale(monkeypatch, mixed_weights):
    monkeypatch.setattr(config, "PENALTY_SCALE", 0.5)
    rec = _rec_with_scores(SCORES, penalty=8.0)
    assert rec.deduction == pytest.approx(8.0 * 0.5)
    assert rec.total == pytest.approx(sum(rec.points.values()) - 8.0 * 0.5)


EXTREMES = {
    "all_quiet": lambda: dict(t=quiet_tech()),
    "all_hot": lambda: dict(t=_hot_tech(), news={"raw": 100.0, "count": 30, "items": []},
                            disc={"raw": 10.0, "items": []}),
    "all_bad": lambda: dict(t=_hot_tech(), news=_bad_news(), disc={"raw": -10.0, "items": []}),
}


@pytest.mark.parametrize("case", list(EXTREMES))
def test_points_sum_within_0_and_abs_weight_sum(case):
    rec = _evaluate(**EXTREMES[case]())
    assert 0 <= sum(rec.points.values()) <= sum(abs(w) for w in config.WEIGHTS.values())


@pytest.mark.parametrize("case", list(EXTREMES))
def test_raw_scores_within_0_and_1(case):
    rec = _evaluate(**EXTREMES[case]())
    assert all(0.0 <= s <= 1.0 for s in rec.scores.values()), rec.scores


def _all_penalties_rec() -> scoring.Recommendation:
    """감점 네 가지가 모두 걸리고 뉴스·공시가 나쁜 극단 입력."""
    return _evaluate(_max_penalty_tech(), news=_bad_news(), disc=_severe_disc())


def test_points_sum_within_0_and_100_with_all_penalties():
    """점수 합(points 값의 합)은 감점과 무관하게 0~100."""
    rec = _all_penalties_rec()
    assert 0 <= sum(rec.points.values()) <= 100, rec.points


def test_total_is_points_sum_minus_scaled_penalty_with_all_penalties():
    """총점 = 점수 합 − penalty × PENALTY_SCALE (0에서 자르지 않음)."""
    rec = _all_penalties_rec()
    assert rec.total == pytest.approx(sum(rec.points.values()) - rec.penalty * config.PENALTY_SCALE)


def test_total_goes_below_zero_when_deduction_exceeds_points_sum():
    """감점이 점수 합보다 크면 총점은 음수가 된다(0으로 자르지 않음)."""
    rec = _all_penalties_rec()
    assert rec.deduction > sum(rec.points.values()), \
        f"전제: 감점이 점수 합보다 커야 함 (points={rec.points}, deduction={rec.deduction})"
    assert rec.total < 0, f"total={rec.total}"


# ── 감점 ──────────────────────────────────────────────────────

def test_penalty_sums_disclosure_and_technical_penalties():
    rec = _evaluate(_max_penalty_tech(), disc=_severe_disc())
    expected = (config.PENALTY_NEGATIVE_DISCLOSURE + config.PENALTY_LIMIT_UP
                + config.PENALTY_OVERHEAT_5D + config.PENALTY_RSI_OVERBOUGHT)
    assert rec.penalty == pytest.approx(expected)


def test_evaluate_total_applies_penalty_scale(monkeypatch):
    monkeypatch.setattr(config, "PENALTY_SCALE", 0.5)
    rec = _evaluate(quiet_tech(), disc=_severe_disc())
    assert rec.penalty == config.PENALTY_NEGATIVE_DISCLOSURE
    assert rec.total == pytest.approx(sum(rec.points.values()) - config.PENALTY_NEGATIVE_DISCLOSURE * 0.5)


@pytest.mark.parametrize("field, at, penalty_name", [
    ("rsi", config.TECH_RSI_OVERBOUGHT, "PENALTY_RSI_OVERBOUGHT"),
    ("change", config.LIMIT_UP_THRESHOLD, "PENALTY_LIMIT_UP"),
    ("ret5", config.TECH_OVERHEAT_5D, "PENALTY_OVERHEAT_5D"),
])
@pytest.mark.parametrize("where", ["below", "exact", "above"])
def test_technical_penalty_threshold_is_inclusive(field, at, penalty_name, where):
    value = {"below": math.nextafter(at, -math.inf), "exact": at, "above": math.nextafter(at, math.inf)}[where]
    t = quiet_tech()
    t[field] = float(value)
    rec = _evaluate(t)
    expected = 0.0 if where == "below" else getattr(config, penalty_name)
    assert rec.penalty == pytest.approx(expected)


@pytest.mark.parametrize("offset, penalized", [(1, False), (0, True), (-1, True)],
                         ids=["above_severe", "exact_severe", "below_severe"])
def test_disclosure_penalty_threshold_is_inclusive(offset, penalized):
    score = config.DISCLOSURE_SEVERE_SCORE + offset
    disc = {"raw": float(score), "items": [{"title": "시험 공시", "datetime": NOW, "score": score}]}
    rec = _evaluate(quiet_tech(), disc=disc)
    assert rec.penalty == (config.PENALTY_NEGATIVE_DISCLOSURE if penalized else 0.0)


# ── 근거 문장 분류 ────────────────────────────────────────────

def test_zero_weight_area_reasons_go_to_notes(mixed_weights):
    t = quiet_tech()
    trend = _flow_trend(t)
    flow_reasons = scoring.score_flow(trend, t)[1]
    assert flow_reasons, "전제: 수급 근거 문장이 생겨야 한다"
    rec = _evaluate(t, trend=trend)
    assert rec.notes == flow_reasons


def test_zero_weight_area_reasons_stay_out_of_reasons_and_warnings(mixed_weights):
    t = quiet_tech()
    trend = _flow_trend(t)
    flow_reasons = scoring.score_flow(trend, t)[1]
    rec = _evaluate(t, trend=trend)
    shown = rec.reasons + rec.warnings
    assert not any(r in line for r in flow_reasons for line in shown)


def test_positive_weight_area_reasons_go_to_reasons(mixed_weights):
    disc = sentiment.analyze_disclosures([disclosure("자기주식취득결정", NOW)], NOW, config.DISCLOSURE_DAYS)
    rec = _evaluate(quiet_tech(), disc=disc)
    assert "공시: 자기주식취득결정" in rec.reasons


def test_negative_weight_area_strong_signal_reasons_go_to_warnings(mixed_weights):
    t = quiet_tech()
    t.update(vol_ratio=3.0, change=0.05)
    vol_score, vol_reasons, _ = scoring.score_volume(t)
    assert vol_score > config.REVERSE_QUIET_SCORE and vol_reasons, "전제: 강한 거래량 신호"
    rec = _evaluate(t)
    expected = [f"{r} → {scoring.REVERSE_NOTES['volume'][0]}" for r in vol_reasons]
    assert all(w in rec.warnings for w in expected)
    assert not any(r in rec.reasons for r in vol_reasons)


def _only_above_ma20_tech() -> dict:
    """추세 조건 중 '종가 > 20일선'만 참 → 추세 원점수 = above_ma20 배점 / TECH_POINTS_MAX."""
    t = quiet_tech()
    t.update(close=10_000.0, ma5=9_900.0, ma20=9_950.0, ma60=10_200.0)
    return t


def test_reverse_quiet_reason_added_when_score_equals_threshold(monkeypatch, mixed_weights):
    t = _only_above_ma20_tech()
    s_tech = scoring.score_technical(t)[0]
    assert s_tech == config.TECH_POINTS["above_ma20"] / config.TECH_POINTS_MAX
    monkeypatch.setattr(config, "REVERSE_QUIET_SCORE", s_tech)     # 현재 설정에서는 5/25 = 0.2와 같은 값
    rec = _evaluate(t)
    assert scoring.REVERSE_NOTES["technical"][1] in rec.reasons


def test_reverse_quiet_reason_not_added_when_score_just_above_threshold(monkeypatch, mixed_weights):
    t = _only_above_ma20_tech()
    s_tech = scoring.score_technical(t)[0]
    monkeypatch.setattr(config, "REVERSE_QUIET_SCORE", math.nextafter(s_tech, -math.inf))
    rec = _evaluate(t)
    assert scoring.REVERSE_NOTES["technical"][1] not in rec.reasons


def test_reverse_quiet_reason_added_with_current_config_for_only_above_ma20():
    """현재 설정(배점 5/25 = REVERSE_QUIET_SCORE 0.2)에서 경계 '이하'가 그대로 동작하는지."""
    if config.WEIGHTS["technical"] >= 0 or (config.TECH_POINTS["above_ma20"] / config.TECH_POINTS_MAX
                                            != config.REVERSE_QUIET_SCORE):
        pytest.skip("현재 설정에서는 이 경계 사례가 성립하지 않음")
    rec = _evaluate(_only_above_ma20_tech())
    assert scoring.REVERSE_NOTES["technical"][1] in rec.reasons


# ── 공식 등락률 보정, 순수성 ──────────────────────────────────

def test_evaluate_uses_official_change_and_limit_up_from_same_day_trend():
    t = quiet_tech()
    trend = [{"date": t["date"], "foreign": 0.0, "institution": 0.0, "individual": 0.0,
              "close": 13_000.0, "change_amount": 3_000.0, "limit_up": True}]
    rec = _evaluate(t, trend=trend)
    assert rec.tech["change"] == pytest.approx(3_000.0 / 10_000.0)
    assert rec.tech["limit_up"] is True


def test_evaluate_ignores_trend_change_from_other_date():
    t = quiet_tech()
    trend = [{"date": t["date"] - dt.timedelta(days=1), "foreign": 0.0, "institution": 0.0, "individual": 0.0,
              "close": 13_000.0, "change_amount": 3_000.0, "limit_up": True}]
    rec = _evaluate(t, trend=trend)
    assert rec.tech["change"] == t["change"]
    assert rec.tech["limit_up"] is False


def test_evaluate_does_not_mutate_input_tech():
    t = quiet_tech()
    del t["limit_up"]
    before = dict(t)
    trend = [{"date": t["date"], "foreign": 0.0, "institution": 0.0, "individual": 0.0,
              "close": 13_000.0, "change_amount": 3_000.0, "limit_up": True}]
    _evaluate(t, trend=trend)
    assert t == before
