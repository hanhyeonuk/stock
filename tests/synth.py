"""테스트용 합성 데이터 생성기 (시드 고정, 네트워크 없음).

conftest.py의 준비물과 개별 테스트가 함께 쓴다.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from krstock import data_sources

KST = data_sources.KST


# ── 합성 데이터 생성기 ──────────────────────────────────────────

def weekdays_ending(end: dt.date, n: int) -> list:
    """end(포함)까지의 평일 n개, 오래된 날짜부터."""
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out[::-1]


def weekdays_between(start: dt.date, end: dt.date) -> list:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def synth_daily(dates: list, seed: int = 0, base: float = 20_000.0,
                vol_base: int = 1_000_000) -> pd.DataFrame:
    """fetch_daily()와 같은 형식의 합성 일봉: [date, open, high, low, close, volume, foreign_ratio], 정수 가격."""
    rng = np.random.RandomState(seed)
    n = len(dates)
    close = np.round(base * np.cumprod(1 + rng.normal(0.0005, 0.015, n)))
    prev = np.concatenate([[close[0]], close[:-1]])
    open_ = np.round(prev * (1 + rng.normal(0, 0.005, n)))
    high = np.maximum(open_, close) + np.round(np.abs(rng.normal(0, 0.01, n)) * close)
    low = np.minimum(open_, close) - np.round(np.abs(rng.normal(0, 0.01, n)) * close)
    volume = rng.randint(vol_base // 2, vol_base * 2, n)
    return pd.DataFrame({
        "date": list(dates),
        "open": open_.astype("int64"), "high": high.astype("int64"),
        "low": low.astype("int64"), "close": close.astype("int64"),
        "volume": volume.astype("int64"),
        "foreign_ratio": np.round(10 + rng.rand(n) * 5, 2),
    })


def synth_trend(daily: pd.DataFrame, seed: int = 0) -> list:
    """fetch_investor_trend()/fetch_investor_history()와 같은 형식의 수급. 최근 날짜가 먼저."""
    rng = np.random.RandomState(seed + 1000)
    rows = []
    prev_close = None
    for d, close in zip(daily["date"], daily["close"]):
        change = 0.0 if prev_close is None else float(close - prev_close)
        rows.append({
            "date": d,
            "foreign": float(rng.randint(-50_000, 50_000)),
            "institution": float(rng.randint(-30_000, 30_000)),
            "individual": float(rng.randint(-60_000, 60_000)),
            "close": float(close),
            "change_amount": change,
            "limit_up": False,
        })
        prev_close = close
    return rows[::-1]


def article(title: str, when: dt.datetime, body: str = "") -> dict:
    """fetch_news() 형식의 기사 한 건."""
    return {"title": title, "body": body, "office": "테스트일보", "datetime": when,
            "url": "https://example.invalid/news"}


def disclosure(title: str, when: dt.datetime) -> dict:
    """fetch_disclosures() 형식의 공시 한 건."""
    return {"title": title, "datetime": when}


def quiet_tech(date: dt.date = dt.date(2026, 12, 8)) -> dict:
    """indicators.compute() 형식의 지표. 거래량·추세 원점수가 모두 0이고 감점도 없게 만든 값."""
    return {
        "date": date, "close": 10_000.0, "change": -0.001, "volume": 1_000_000.0,
        "vol_ratio": 0.8, "avg_value20": 1e10, "recent_value": 3e10,
        "ma5": 9_900.0, "ma20": 10_100.0, "ma60": 10_200.0, "high60": 12_000.0,
        "rsi": 40.0, "ret5": -0.01, "ret20": -0.02, "close_pos": 0.5, "limit_up": False,
    }
