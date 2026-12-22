"""screener.candidate_pool(): 거래대금 상위 절반 + 회전율(거래대금 ÷ 시가총액) 상위 절반, 중복 없음, 크기 준수."""
from __future__ import annotations

import pandas as pd
import pytest

from krstock import screener


@pytest.fixture
def universe() -> pd.DataFrame:
    """거래대금 순위와 회전율 순위가 다르게 만든 종목 10개. A는 거래대금·회전율 모두 1위."""
    rows = [
        # Code, Amount, Marcap  → Turnover
        ("A", 900e8, 1_000e8),   # 0.90  (거래대금 1위, 회전율 1위)
        ("B", 800e8, 10_000e8),  # 0.08  (거래대금 2위)
        ("C", 700e8, 20_000e8),  # 0.035 (거래대금 3위)
        ("D", 600e8, 30_000e8),  # 0.02
        ("E", 100e8, 125e8),     # 0.80  (회전율 2위)
        ("F", 90e8, 150e8),      # 0.60  (회전율 3위)
        ("G", 80e8, 200e8),      # 0.40  (회전율 4위)
        ("H", 70e8, 350e8),      # 0.20
        ("I", 60e8, 600e8),      # 0.10
        ("J", 50e8, 5_000e8),    # 0.01
    ]
    return pd.DataFrame(rows, columns=["Code", "Amount", "Marcap"])


def codes(df: pd.DataFrame) -> list:
    return list(df["Code"])


def test_candidate_pool_takes_top_half_by_trading_value(universe):
    pool = screener.candidate_pool(universe, 4)
    assert codes(pool)[:2] == ["A", "B"]


def test_candidate_pool_fills_rest_by_turnover_excluding_value_picks(universe):
    pool = screener.candidate_pool(universe, 4)
    assert codes(pool)[2:] == ["E", "F"]


def test_candidate_pool_has_no_duplicate_codes(universe):
    pool = screener.candidate_pool(universe, 6)
    assert len(set(codes(pool))) == len(pool)


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8])
def test_candidate_pool_returns_exactly_size_when_enough_stocks(universe, size):
    assert len(screener.candidate_pool(universe, size)) == size


def test_candidate_pool_odd_size_gives_extra_slot_to_turnover(universe):
    pool = screener.candidate_pool(universe, 5)
    assert codes(pool) == ["A", "B", "E", "F", "G"]


def test_candidate_pool_returns_all_stocks_once_when_fewer_than_size(universe):
    pool = screener.candidate_pool(universe, 80)
    assert sorted(codes(pool)) == sorted(codes(universe))
