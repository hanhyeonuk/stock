"""backtest: 신호일 D 이후 데이터 차단(§4-1), 진입·청산·비용 규칙, 상한가 체결 판정(is_fillable).

run()은 네이버 수집 함수(fetch_daily, fetch_investor_history, fetch_disclosure_history, fetch_index_daily,
load_universe)와 now_kst를 합성 시장으로 바꿔 네트워크 없이 돌린다. 캐시는 실행마다 다른 tmp 폴더를 써서
두 번째 실행이 첫 실행의 캐시를 읽어 비교가 무의미해지는 일을 막는다.
"""
from __future__ import annotations

import copy
import datetime as dt
import math
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from krstock import backtest, config, data_sources, indicators

from synth import KST, disclosure, synth_daily, synth_trend, weekdays_between

NOW = dt.datetime(2026, 12, 8, 16, 0, tzinfo=KST)        # 화요일 장 마감 후
RUN_ARGS = dict(days=6, top=2, holds=(1, 3), min_value=0, entry="open", workers=1)
# code: (이름, 시장, 상장주식수, 시작 가격, 평균 거래량)
STOCKS = {
    "000010": ("가나전자", "KOSPI", 12_000_000, 20_000, 1_000_000),
    "000020": ("다라화학", "KOSPI", 30_000_000, 45_000, 600_000),
    "000030": ("마바바이오", "KOSDAQ", 9_000_000, 15_000, 2_500_000),
    "000040": ("사아중공업", "KOSDAQ", 20_000_000, 30_000, 400_000),
}
SIGNAL_INDEX = 2
BREAKOUT_CODE = "000030"
DISC_TITLES = ["자기주식취득결정", "단일판매ㆍ공급계약체결", "유상증자결정", "기타경영사항", "투자주의종목지정"]
SCORE_COLS = (["code", "total", "penalty", "change", "vol_ratio", "rsi", "reasons"]
              + list(config.WEIGHTS) + [f"s_{k}" for k in config.WEIGHTS])


def at(d: dt.date, hour: int = 6, minute: int = 50, second: int = 0) -> dt.datetime:
    return dt.datetime.combine(d, dt.time(hour, minute, second), tzinfo=KST)


def _make_breakout(df: pd.DataFrame, d: dt.date) -> None:
    """d일 종가를 직전 60거래일 고가 위로 올려 신고가 돌파일로 만든다(미래 고가가 high60에 섞이면 점수가 바뀌게)."""
    i = int(df.index[df["date"] == d][0])
    top = int(max(df["high"].iloc[max(0, i - 60):i].max(), df["close"].iloc[i - 1]) * 1.01)
    df.loc[i, ["close", "high"]] = top
    df.loc[i, "open"] = min(int(df.loc[i, "open"]), top)


class Market:
    """합성 시장. run()이 부르는 수집 함수를 같은 이름의 메서드로 흉내 낸다."""

    def __init__(self):
        self.calendar = weekdays_between(NOW.date() - dt.timedelta(days=400), NOW.date())
        # run()이 고를 신호일 중 SIGNAL_INDEX번째 (뒤에 신호일이 더 남아 있어 오염 반영 여부를 확인할 수 있다)
        n_signal = RUN_ARGS["days"] + max(RUN_ARGS["holds"])
        self.signal_day = self.calendar[-n_signal + SIGNAL_INDEX]
        self.daily, self.flows, self.discs, self.shares = {}, {}, {}, {}
        for i, (code, (_, _, shares, price, vol)) in enumerate(STOCKS.items()):
            self.daily[code] = synth_daily(self.calendar, seed=i, base=price, vol_base=vol)
            if code == BREAKOUT_CODE:
                _make_breakout(self.daily[code], self.signal_day)
            self.flows[code] = synth_trend(self.daily[code], seed=i)
            self.discs[code] = [disclosure(DISC_TITLES[(j + i) % len(DISC_TITLES)], at(d))
                                for j, d in enumerate(self.calendar[-40::4 + i])][::-1]   # 최근 공시가 먼저
            self.shares[code] = shares

    def copy(self) -> "Market":
        return copy.deepcopy(self)

    # ── run()이 부르는 함수 ──
    def load_universe(self) -> pd.DataFrame:
        rows = []
        for code, (name, market, shares, _, _) in STOCKS.items():
            last = self.daily[code].iloc[-1]
            rows.append({"Code": code, "Name": name, "Market": market, "Dept": "", "Close": float(last["close"]),
                         "ChangeRatio": 0.0, "Volume": float(last["volume"]),
                         "Amount": float(last["close"] * last["volume"]), "Marcap": float(shares * last["close"])})
        return pd.DataFrame(rows, columns=data_sources.UNIVERSE_COLUMNS)

    def fetch_index_daily(self, symbol, start, end) -> pd.DataFrame:
        dates = [d for d in self.calendar if start <= d <= end]
        level = 2_500.0 if symbol == "KOSPI" else 800.0
        values = level + np.arange(len(dates), dtype=float)
        return pd.DataFrame({"date": dates, "open": values, "high": values + 5, "low": values - 5, "close": values + 1})

    def fetch_daily(self, code, days, end=None) -> pd.DataFrame:
        df = self.daily[code]
        start = end - dt.timedelta(days=days)
        return df[(df["date"] >= start) & (df["date"] <= end)].reset_index(drop=True).copy()

    def fetch_investor_history(self, code, since) -> list:
        return [dict(x) for x in self.flows[code]]

    def fetch_disclosure_history(self, code, since, max_pages=5) -> list:
        return [dict(x) for x in self.discs[code]]

    def run(self, monkeypatch, cache_dir, **overrides) -> backtest.BacktestResult:
        monkeypatch.setattr(data_sources, "now_kst", lambda: NOW)
        for name in ("load_universe", "fetch_index_daily", "fetch_daily",
                     "fetch_investor_history", "fetch_disclosure_history"):
            monkeypatch.setattr(data_sources, name, getattr(self, name))
        monkeypatch.setattr(backtest, "CACHE_DIR", cache_dir)
        return backtest.run(**{**RUN_ARGS, **overrides})


def scores_on(res, d) -> pd.DataFrame:
    rows = res.rows[res.rows["date"] == d]
    return rows.sort_values("code")[SCORE_COLS].reset_index(drop=True)


def scores_after(res, d) -> pd.DataFrame:
    rows = res.rows[res.rows["date"] > d]
    return rows.sort_values(["date", "code"])[["date"] + SCORE_COLS].reset_index(drop=True)


@pytest.fixture
def market():
    return Market()


@pytest.fixture
def baseline(market, monkeypatch, tmp_path):
    res = market.run(monkeypatch, tmp_path / "cache_base")
    assert len(res.signal_dates) == RUN_ARGS["days"]
    assert set(res.rows["code"]) == set(STOCKS), "전제: 모든 종목이 후보에 들어가야 한다"
    return res


@pytest.fixture
def signal_day(market, baseline):
    """뒤에 신호일이 더 남아 있는 중간 신호일 D (오염이 실제로 반영됐는지 확인하는 데 쓴다)."""
    assert baseline.signal_dates[SIGNAL_INDEX] == market.signal_day
    return market.signal_day


def test_synthetic_market_signal_day_is_breakout_for_breakout_code(market):
    """전제 확인: D일 BREAKOUT_CODE는 신고가 돌파라 미래 고가가 high60에 섞이면 추세 점수가 달라진다."""
    f = indicators.frame(market.daily[BREAKOUT_CODE], config.FLOW_DAYS).set_index("date")
    assert f.loc[market.signal_day, "close"] >= f.loc[market.signal_day, "high60"]


def _run_poisoned(poisoned: Market, monkeypatch, tmp_path):
    return poisoned.run(monkeypatch, tmp_path / "cache_poisoned")


# ── 미래 데이터 차단 ──────────────────────────────────────────

def test_backtest_signal_scores_ignore_prices_after_signal_date(market, baseline, signal_day, monkeypatch, tmp_path):
    poisoned = market.copy()
    for df in poisoned.daily.values():
        later = df["date"] > signal_day
        df.loc[later, ["open", "high", "low", "close"]] *= 3
        df.loc[later, "volume"] *= 50
    res = _run_poisoned(poisoned, monkeypatch, tmp_path)
    assert not scores_after(baseline, signal_day).equals(scores_after(res, signal_day)), "전제: 오염이 D 이후 점수에 반영돼야 한다"
    pd.testing.assert_frame_equal(scores_on(baseline, signal_day), scores_on(res, signal_day))


def test_backtest_signal_scores_ignore_investor_flows_after_signal_date(market, baseline, signal_day, monkeypatch, tmp_path):
    poisoned = market.copy()
    for rows in poisoned.flows.values():
        for x in rows:
            if x["date"] > signal_day:
                x.update(foreign=1e9, institution=1e9, change_amount=x["close"] * 0.29, limit_up=True)
    res = _run_poisoned(poisoned, monkeypatch, tmp_path)
    assert not scores_after(baseline, signal_day).equals(scores_after(res, signal_day)), "전제: 오염이 D 이후 점수에 반영돼야 한다"
    pd.testing.assert_frame_equal(scores_on(baseline, signal_day), scores_on(res, signal_day))


def test_backtest_signal_scores_ignore_disclosures_after_signal_date(market, baseline, signal_day, monkeypatch, tmp_path):
    poisoned = market.copy()
    later = [d for d in poisoned.calendar if d > signal_day]
    for rows in poisoned.discs.values():
        rows[:0] = [disclosure("관리종목지정", at(later[1], 18, 0)),
                    disclosure("전환사채권발행결정", at(later[0])),
                    disclosure("유상증자결정", at(signal_day + dt.timedelta(days=1), 0, 0, 1))]
    res = _run_poisoned(poisoned, monkeypatch, tmp_path)
    assert not scores_after(baseline, signal_day).equals(scores_after(res, signal_day)), "전제: 오염이 D 이후 점수에 반영돼야 한다"
    pd.testing.assert_frame_equal(scores_on(baseline, signal_day), scores_on(res, signal_day))


def test_backtest_uses_investor_flow_dated_signal_date(market, baseline, signal_day, monkeypatch, tmp_path):
    """대조군: D 당일 수급은 점수에 들어가야 한다(date ≤ D)."""
    changed = market.copy()
    for rows in changed.flows.values():
        for x in rows:
            if x["date"] == signal_day:
                x.update(foreign=1e9, institution=1e9)
    res = _run_poisoned(changed, monkeypatch, tmp_path)
    assert not scores_on(baseline, signal_day)["s_flow"].equals(scores_on(res, signal_day)["s_flow"])


def test_backtest_counts_disclosure_on_signal_date_regardless_of_time(market, baseline, signal_day, monkeypatch, tmp_path):
    """대조군: D 23:59:59 공시도 날짜가 D라 반영된다(시각 무시)."""
    changed = market.copy()
    code = "000010"
    changed.discs[code].insert(0, disclosure("유상증자결정", at(signal_day, 23, 59, 59)))
    res = _run_poisoned(changed, monkeypatch, tmp_path)
    before = scores_on(baseline, signal_day).set_index("code").loc[code, "s_disclosure"]
    after = scores_on(res, signal_day).set_index("code").loc[code, "s_disclosure"]
    assert after < before


# ── 진입·청산·비용 ────────────────────────────────────────────

def _price(market: Market, code: str, d: dt.date, col: str) -> float:
    df = market.daily[code]
    return float(df.loc[df["date"] == d, col].iloc[0])


def test_backtest_open_entry_buys_next_day_open_and_sells_close_after_hold(market, baseline):
    cal, cost = baseline.calendar, config.ROUND_TRIP_COST_PCT / 100
    row = baseline.rows.sort_values(["date", "code"]).iloc[0]
    i = cal.index(row["date"])
    entry = _price(market, row["code"], cal[i + 1], "open")
    for h in RUN_ARGS["holds"]:
        expected = _price(market, row["code"], cal[i + h], "close") / entry - 1 - cost
        assert row[f"ret_{h}"] == pytest.approx(expected)


def test_backtest_close_entry_buys_signal_day_close(market, monkeypatch, tmp_path):
    res = market.run(monkeypatch, tmp_path / "cache_close", entry="close")
    cal, cost = res.calendar, config.ROUND_TRIP_COST_PCT / 100
    row = res.rows[res.rows["fillable"]].sort_values(["date", "code"]).iloc[0]
    i = cal.index(row["date"])
    entry = _price(market, row["code"], row["date"], "close")
    expected = _price(market, row["code"], cal[i + 1], "close") / entry - 1 - cost
    assert row["ret_1"] == pytest.approx(expected)


def test_backtest_limit_up_gap_open_is_unfillable_and_has_no_return(market, signal_day, monkeypatch, tmp_path):
    changed = market.copy()
    code = "000020"
    df = changed.daily[code]
    nxt = changed.calendar[changed.calendar.index(signal_day) + 1]
    signal_close = _price(changed, code, signal_day, "close")
    df.loc[df["date"] == nxt, ["open", "high"]] = math.ceil(signal_close * 1.30)
    res = changed.run(monkeypatch, tmp_path / "cache_gap")
    row = res.rows[(res.rows["date"] == signal_day) & (res.rows["code"] == code)].iloc[0]
    assert not row["fillable"]
    assert all(math.isnan(row[f"ret_{h}"]) for h in RUN_ARGS["holds"])


# ── is_fillable ───────────────────────────────────────────────

SIGNAL_CLOSE = 10_000.0
TECH_OK = {"limit_up": False, "change": 0.0}


def test_open_entry_fillable_for_ordinary_gap():
    assert backtest.is_fillable("open", SIGNAL_CLOSE * 1.05, SIGNAL_CLOSE, TECH_OK) is True


def test_open_entry_unfillable_for_limit_up_open():
    assert backtest.is_fillable("open", SIGNAL_CLOSE * 1.30, SIGNAL_CLOSE, TECH_OK) is False


def _limit_up_gap_exact() -> Fraction:
    """config.LIMIT_UP_GAP을 설정에 적힌 10진수 값 그대로(부동소수 오차 없이) 나타낸 값."""
    return Fraction(repr(config.LIMIT_UP_GAP))


# 이름: (경계 가격 → D+1 시가, 체결 가능 여부). 경계 가격 = SIGNAL_CLOSE × (1 + LIMIT_UP_GAP), 현재 설정에서 12950.
# 기대값은 수학적 의미 '갭(시가 ÷ 신호일 종가 − 1) < LIMIT_UP_GAP이면 체결'로 정한다.
OPEN_PRICE_CASES = {
    "float_just_below": (lambda b: math.nextafter(b, -math.inf), True),
    "exact": (lambda b: b, False),
    "float_just_above": (lambda b: math.nextafter(b, math.inf), False),
    "one_won_below": (lambda b: b - 1, True),
    "one_won_above": (lambda b: b + 1, False),
}


@pytest.mark.parametrize("case", list(OPEN_PRICE_CASES))
def test_open_entry_fillable_only_when_price_gap_below_limit(case):
    """기준값(config.LIMIT_UP_GAP)은 그대로 두고 D+1 시가를 경계 가격 주변으로 흔들어 '갭 미만이면 체결'을 시험한다."""
    limit = _limit_up_gap_exact()
    boundary = Fraction(SIGNAL_CLOSE) * (1 + limit)
    assert boundary.denominator == 1, "전제: 경계 가격이 정수라 부동소수로 정확히 표현된다"
    shift, expected = OPEN_PRICE_CASES[case]
    price = shift(float(boundary))
    assert (Fraction(price) / Fraction(SIGNAL_CLOSE) - 1 < limit) is expected, "전제: 기대값 = 수학적 갭 비교"
    assert backtest.is_fillable("open", price, SIGNAL_CLOSE, TECH_OK) is expected


def test_open_entry_unfillable_when_integer_prices_gap_exactly_limit():
    """정수 호가에서 갭이 수학적으로 정확히 LIMIT_UP_GAP이면 '이상'이므로 체결 불가여야 한다."""
    gap = Fraction(repr(config.LIMIT_UP_GAP))
    signal_close = gap.denominator * 100
    price = signal_close * (1 + gap)
    assert price.denominator == 1, "전제: 정수 가격"
    assert backtest.is_fillable("open", float(price), float(signal_close), TECH_OK) is False


@pytest.mark.parametrize("price", [float("nan"), 0.0, -1.0], ids=["nan", "zero", "negative"])
def test_open_entry_unfillable_without_valid_price(price):
    assert backtest.is_fillable("open", price, SIGNAL_CLOSE, TECH_OK) is False


def test_close_entry_unfillable_when_limit_up():
    assert backtest.is_fillable("close", SIGNAL_CLOSE, SIGNAL_CLOSE, {"limit_up": True, "change": 0.0}) is False


def test_close_entry_fillable_when_not_limit_up_and_small_change():
    assert backtest.is_fillable("close", SIGNAL_CLOSE, SIGNAL_CLOSE, {"limit_up": False, "change": 0.05}) is True


@pytest.mark.parametrize("where, expected", [("below", True), ("exact", False), ("above", False)])
def test_close_entry_change_boundary(where, expected):
    gap = config.LIMIT_UP_GAP
    change = {"below": math.nextafter(gap, -math.inf), "exact": gap, "above": math.nextafter(gap, math.inf)}[where]
    tech = {"limit_up": False, "change": change}
    assert backtest.is_fillable("close", SIGNAL_CLOSE, SIGNAL_CLOSE, tech) is expected
