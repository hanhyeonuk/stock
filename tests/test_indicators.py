"""indicators: frame()의 마지막 행과 compute()가 같은 값을 내는지, 각 행이 그 날짜까지의 데이터만 쓰는지."""
from __future__ import annotations

import math

import pandas as pd
import pytest

from krstock import config, indicators


def _same(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return a == pytest.approx(b, rel=1e-12, abs=1e-12)
    return a == b


def _diff(expected: dict, actual: dict) -> dict:
    keys = set(expected) | set(actual)
    return {k: (expected.get(k), actual.get(k)) for k in keys if not _same(expected.get(k), actual.get(k))}


@pytest.mark.parametrize("bars", [30, 90], ids=["ma60_nan", "full_history"])
def test_compute_full_day_equals_last_row_of_frame(make_daily, bars):
    df = make_daily(n=bars)
    expected = indicators.frame(df, config.FLOW_DAYS).iloc[-1].to_dict()
    actual = indicators.compute(df, 1.0, config.FLOW_DAYS)
    assert _diff(expected, actual) == {}


def test_compute_intraday_divides_vol_ratio_by_progress_power(daily):
    progress = 0.4
    expected = indicators.frame(daily, config.FLOW_DAYS).iloc[-1]["vol_ratio"] / progress ** config.VOLUME_INTRADAY_EXPONENT
    actual = indicators.compute(daily, progress, config.FLOW_DAYS)["vol_ratio"]
    assert actual == pytest.approx(expected, rel=1e-12)


def test_compute_intraday_leaves_fields_other_than_vol_ratio_unchanged(daily):
    expected = indicators.frame(daily, config.FLOW_DAYS).iloc[-1].to_dict()
    actual = indicators.compute(daily, 0.4, config.FLOW_DAYS)
    assert set(_diff(expected, actual)) == {"vol_ratio"}


@pytest.mark.parametrize("k", [0, 1, 19, 20, 59, 60, 75])
def test_frame_row_uses_only_data_up_to_its_date(make_daily, k):
    df = make_daily(n=90)
    full_row = indicators.frame(df, config.FLOW_DAYS).iloc[k].to_dict()
    prefix_row = indicators.frame(df.iloc[:k + 1], config.FLOW_DAYS).iloc[-1].to_dict()
    assert _diff(full_row, prefix_row) == {}


@pytest.mark.parametrize("k", [0, 1, 19, 20, 59, 60, 75])
def test_frame_rows_unchanged_when_later_rows_change(make_daily, k):
    """k 이후 가격을 3배, 거래량을 50배로 바꿔도 k까지의 행은 그대로여야 한다(rolling max·mean의 미래 참조 검출)."""
    df = make_daily(n=90)
    future = df.copy()
    future.loc[k + 1:, ["open", "high", "low", "close"]] *= 3
    future.loc[k + 1:, "volume"] *= 50
    pd.testing.assert_frame_equal(indicators.frame(df, config.FLOW_DAYS).iloc[:k + 1],
                                  indicators.frame(future, config.FLOW_DAYS).iloc[:k + 1])


def test_frame_recent_value_sums_last_flow_days_trading_values(daily):
    flow_days = 4
    expected = float((daily["close"] * daily["volume"]).iloc[-flow_days:].sum())
    assert indicators.frame(daily, flow_days).iloc[-1]["recent_value"] == pytest.approx(expected)


def test_frame_vol_ratio_compares_with_previous_20_day_average(daily):
    expected = daily["volume"].iloc[-1] / daily["volume"].iloc[-21:-1].mean()
    assert indicators.frame(daily).iloc[-1]["vol_ratio"] == pytest.approx(expected)
