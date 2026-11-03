"""종목 필터와 후보 선정. 실시간 추천과 백테스트가 같은 규칙을 쓴다."""
from __future__ import annotations

import pandas as pd

from . import config


def static_filter(universe: pd.DataFrame, market: str = "ALL") -> pd.DataFrame:
    """날짜와 무관한 필터: 시장, 우선주·스팩·리츠·관리종목 제외."""
    df = universe[universe["Market"].isin(config.MARKETS)]
    if market != "ALL":
        df = df[df["Market"] == market]
    df = df[df["Code"].str.endswith("0")]                       # 우선주 제외 (코드 끝자리 0 = 보통주)
    df = df[~df["Dept"].str.contains("|".join(config.EXCLUDE_DEPTS), na=False)]
    df = df[~df["Name"].str.contains("|".join(config.EXCLUDE_NAME_WORDS), na=False)]
    return df


def liquidity_filter(df: pd.DataFrame, min_value: float) -> pd.DataFrame:
    """그날 시세 기준 필터: 거래대금, 시가총액, 주가."""
    return df[(df["Amount"] >= min_value) & (df["Marcap"] >= config.MIN_MARKET_CAP)
              & (df["Close"] >= config.MIN_PRICE) & (df["Volume"] > 0)]


def candidate_pool(df: pd.DataFrame, size: int) -> pd.DataFrame:
    """거래대금 상위 절반 + 회전율(거래대금/시총) 상위 절반.

    대형주만 뽑히지 않도록, 시총 대비 거래가 몰린 중소형주도 함께 후보에 올린다.
    """
    df = df.assign(Turnover=df["Amount"] / df["Marcap"])
    half = size // 2
    by_value = df.nlargest(half, "Amount")
    by_turnover = df.drop(by_value.index).nlargest(size - half, "Turnover")
    return pd.concat([by_value, by_turnover])
