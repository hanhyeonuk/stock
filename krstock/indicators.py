"""일봉 데이터로 거래량·추세·모멘텀 지표 계산.

frame()은 모든 날짜의 지표를 한 번에 계산하고(백테스트용), compute()는 마지막 날짜만 꺼낸다(실시간 추천용).
두 경로가 같은 계산을 쓰므로 백테스트 결과가 실제 추천 로직과 어긋나지 않는다.
"""
from __future__ import annotations

import pandas as pd

from . import config


def rsi_series(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss
    return (100 - 100 / (1 + rs)).where(loss != 0, 100.0)


def frame(df: pd.DataFrame, flow_days: int = 3) -> pd.DataFrame:
    """날짜별 지표 표. 각 행은 그 날짜까지의 데이터만 사용한다(미래 데이터 미사용).

    flow_days: 수급 비교용 최근 거래대금 합계 기간.
    """
    close, high, low, volume = df["close"], df["high"], df["low"], df["volume"]
    value = close * volume
    day_range = high - low
    out = pd.DataFrame({
        "date": df["date"],
        "close": close.astype(float),
        "change": close / close.shift(1) - 1,
        "volume": volume.astype(float),
        "vol_ratio": volume / volume.shift(1).rolling(20, min_periods=1).mean(),
        "avg_value20": value.shift(1).rolling(20, min_periods=1).mean(),
        "recent_value": value.rolling(flow_days, min_periods=1).sum(),
        "ma5": close.rolling(5).mean(),
        "ma20": close.rolling(20).mean(),
        "ma60": close.rolling(60).mean(),
        "high60": high.shift(1).rolling(60, min_periods=1).max(),
        "rsi": rsi_series(close),
        "ret5": close / close.shift(5) - 1,
        "ret20": close / close.shift(20) - 1,
        "close_pos": ((close - low) / day_range).where(day_range > 0, 0.5),
    })
    return out.set_index(df.index)


def compute(df: pd.DataFrame, progress: float = 1.0, flow_days: int = 3) -> dict:
    """마지막 봉(오늘 또는 직전 거래일) 기준 지표.

    progress: 장중 실행 시 정규장 진행률. 오늘 거래량을 하루치로 환산하는 데 쓴다.
    """
    t = frame(df, flow_days).iloc[-1].to_dict()
    # 장 초반에 거래가 몰리므로 진행률로 단순 나누면 과대 추정된다 → 1보다 작은 지수로 완화
    t["vol_ratio"] /= progress ** config.VOLUME_INTRADAY_EXPONENT
    return t
