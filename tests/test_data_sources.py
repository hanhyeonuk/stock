"""data_sources: apply_live_quote()의 오늘 봉 갱신 규칙, 네이버 응답 파싱 계약(_get 대체), 실제 접속 통합 테스트."""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd
import pytest

from krstock import data_sources

from synth import KST

WED = dt.date(2026, 12, 9)        # 수요일
TUE = dt.date(2026, 12, 8)
FRI = dt.date(2026, 12, 11)
SAT = dt.date(2026, 12, 12)
DAILY_COLUMNS = ["date", "open", "high", "low", "close", "volume", "foreign_ratio"]


def at(d: dt.date, hour: int, minute: int = 0, second: int = 0) -> dt.datetime:
    return dt.datetime.combine(d, dt.time(hour, minute, second), tzinfo=KST)


def quote_like(bar: pd.Series, **changes) -> dict:
    """마지막 봉과 같은 시고저종의 시세. changes로 일부만 바꾼다."""
    q = {"code": "000010", "price": float(bar["close"]), "open": float(bar["open"]), "high": float(bar["high"]),
         "low": float(bar["low"]), "volume": float(bar["volume"]), "value": 0.0, "change": 0.0,
         "limit_up": False, "marcap": 0.0}
    q.update(changes)
    return q


def new_quote(bar: pd.Series) -> dict:
    return quote_like(bar, price=float(bar["close"]) + 300, open=float(bar["close"]) + 100,
                      high=float(bar["close"]) + 400, low=float(bar["close"]) + 50, volume=123_456.0)


# ── apply_live_quote ──────────────────────────────────────────

def test_apply_live_quote_ignores_weekend(make_daily):
    daily = make_daily(n=30, end=FRI)
    before = daily.copy()
    assert data_sources.apply_live_quote(daily, new_quote(daily.iloc[-1]), at(SAT, 10)) is False
    pd.testing.assert_frame_equal(daily, before)


def test_apply_live_quote_ignores_time_before_market_open(make_daily):
    daily = make_daily(n=30, end=TUE)
    before = daily.copy()
    assert data_sources.apply_live_quote(daily, new_quote(daily.iloc[-1]), at(WED, 8, 59, 59)) is False
    pd.testing.assert_frame_equal(daily, before)


def test_apply_live_quote_applies_exactly_at_market_open(make_daily):
    daily = make_daily(n=30, end=TUE)
    assert data_sources.apply_live_quote(daily, new_quote(daily.iloc[-1]), at(WED, 9)) is True


def test_apply_live_quote_ignores_holiday_quote_equal_to_last_bar(make_daily):
    """휴장일: 시세가 마지막 봉(전 거래일)과 시고저종이 같으면 새 봉을 만들지 않는다."""
    daily = make_daily(n=30, end=TUE)
    before = daily.copy()
    assert data_sources.apply_live_quote(daily, quote_like(daily.iloc[-1]), at(WED, 10)) is False
    pd.testing.assert_frame_equal(daily, before)


def test_apply_live_quote_holiday_check_ignores_volume_difference(make_daily):
    daily = make_daily(n=30, end=TUE)
    q = quote_like(daily.iloc[-1], volume=float(daily.iloc[-1]["volume"]) + 1)
    assert data_sources.apply_live_quote(daily, q, at(WED, 10)) is False
    assert len(daily) == 30


def test_apply_live_quote_replaces_today_bar(make_daily):
    daily = make_daily(n=30, end=WED)
    q = new_quote(daily.iloc[-1])
    assert data_sources.apply_live_quote(daily, q, at(WED, 11)) is True
    last = daily.iloc[-1]
    assert len(daily) == 30 and last["date"] == WED
    assert [last[c] for c in ("open", "high", "low", "close", "volume")] == \
           [q["open"], q["high"], q["low"], q["price"], q["volume"]]


def test_apply_live_quote_replaces_today_bar_even_when_prices_unchanged(make_daily):
    daily = make_daily(n=30, end=WED)
    q = quote_like(daily.iloc[-1], volume=999_999.0)
    assert data_sources.apply_live_quote(daily, q, at(WED, 11)) is True
    assert daily.iloc[-1]["volume"] == 999_999.0


def test_apply_live_quote_appends_new_today_bar(make_daily):
    daily = make_daily(n=30, end=TUE)
    prev = daily.iloc[-1].copy()
    q = new_quote(prev)
    assert data_sources.apply_live_quote(daily, q, at(WED, 10)) is True
    last = daily.iloc[-1]
    assert len(daily) == 31 and last["date"] == WED
    assert [last[c] for c in ("open", "high", "low", "close", "volume")] == \
           [q["open"], q["high"], q["low"], q["price"], q["volume"]]


def test_apply_live_quote_new_bar_keeps_previous_foreign_ratio(make_daily):
    daily = make_daily(n=30, end=TUE)
    prev_ratio = daily.iloc[-1]["foreign_ratio"]
    data_sources.apply_live_quote(daily, new_quote(daily.iloc[-1]), at(WED, 10))
    assert daily.iloc[-1]["foreign_ratio"] == prev_ratio


@pytest.mark.parametrize("field", ["volume", "price"])
def test_apply_live_quote_ignores_quote_without_trades(make_daily, field):
    daily = make_daily(n=30, end=TUE)
    q = new_quote(daily.iloc[-1])
    q[field] = 0.0
    assert data_sources.apply_live_quote(daily, q, at(WED, 10)) is False
    assert len(daily) == 30


# ── 네이버 응답 파싱 (_get 대체) ──────────────────────────────

class FakeResp:
    def __init__(self, text: str):
        self.text = text

    def json(self):
        return json.loads(self.text)


SISE_TEXT = """
[['날짜', '시가', '고가', '저가', '종가', '거래량', '외국인소진율'],
["20261204", 10000, 10500, 9900, 10400, 120000, 12.5],
["20261207", 10400, 10400, 10400, 10400, 0, 12.5],
["20261208", 10400, 10800, 10300, 10700, 150000, 12.6]
]
"""


@pytest.fixture
def sise(monkeypatch):
    calls = []

    def fake_get(url, params=None, retries=3):
        calls.append((url, params))
        return FakeResp(SISE_TEXT)

    monkeypatch.setattr(data_sources, "_get", fake_get)
    return calls


def test_fetch_daily_returns_contract_columns(sise):
    assert list(data_sources.fetch_daily("000010", 30, TUE).columns) == DAILY_COLUMNS


def test_fetch_daily_drops_zero_volume_rows(sise):
    df = data_sources.fetch_daily("000010", 30, TUE)
    assert (df["volume"] > 0).all() and len(df) == 2


def test_fetch_daily_sorted_oldest_first_with_date_objects(sise):
    df = data_sources.fetch_daily("000010", 30, TUE)
    assert list(df["date"]) == [dt.date(2026, 12, 4), TUE]
    assert list(df.index) == [0, 1]


def test_fetch_daily_requests_days_window_ending_at_end(sise):
    data_sources.fetch_daily("000010", 30, TUE)
    params = sise[0][1]
    assert (params["startTime"], params["endTime"]) == ((TUE - dt.timedelta(days=30)).strftime("%Y%m%d"), "20261208")


TREND_JSON = json.dumps([
    {"bizdate": "20261208", "foreignerPureBuyQuant": "+1,200", "organPureBuyQuant": "-300",
     "individualPureBuyQuant": "-900", "closePrice": "13,000", "compareToPreviousClosePrice": "+3,000",
     "compareToPreviousPrice": {"code": "1", "name": "UPPER_LIMIT"}},
    {"bizdate": "20261207", "foreignerPureBuyQuant": "-50", "organPureBuyQuant": "20",
     "individualPureBuyQuant": "30", "closePrice": "10,000", "compareToPreviousClosePrice": "-100",
     "compareToPreviousPrice": {"code": "5", "name": "FALLING"}},
])


@pytest.fixture
def trend_api(monkeypatch):
    monkeypatch.setattr(data_sources, "_get", lambda url, params=None, retries=3: FakeResp(TREND_JSON))


def test_fetch_investor_trend_parses_signed_numbers(trend_api):
    first = data_sources.fetch_investor_trend("000010")[0]
    assert (first["foreign"], first["institution"], first["close"], first["change_amount"]) == \
           (1200.0, -300.0, 13000.0, 3000.0)


def test_fetch_investor_trend_marks_limit_up_only_for_upper_limit(trend_api):
    rows = data_sources.fetch_investor_trend("000010")
    assert [r["limit_up"] for r in rows] == [True, False]


def test_fetch_investor_trend_keeps_most_recent_first(trend_api):
    rows = data_sources.fetch_investor_trend("000010")
    assert [r["date"] for r in rows] == [TUE, dt.date(2026, 12, 7)]


# ── 통합 테스트 (실제 네이버 접속, -m network로만 실행) ───────

@pytest.mark.network
def test_network_fetch_daily_follows_contract():
    df = data_sources.fetch_daily("005930", 30)
    assert list(df.columns) == DAILY_COLUMNS
    assert len(df) > 0
    assert list(df["date"]) == sorted(df["date"])
    assert (df["volume"] > 0).all()
