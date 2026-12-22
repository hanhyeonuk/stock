"""과거 데이터로 추천 로직을 검증하는 백테스트.

규칙
- 신호: D일 장 마감 데이터로 점수 계산. D일까지의 데이터만 사용한다(미래 데이터 미사용).
- 진입(entry="open"): D+1일 시가 매수. 장 마감 후~다음 날 아침에 프로그램을 돌리는 경우.
  진입(entry="close"): D일 종가 매수. 장 마감 직전(15:20 종가 단일가)에 돌려 바로 사는 경우.
  이때 D일 데이터는 15:20 시점이라 실제와 조금 다를 수 있다.
- 청산: D+h일 종가 매도 (h = 보유 거래일 수).
- 비용: 왕복 수수료·세금·슬리피지를 수익률에서 차감.
- 상한가에 걸려 살 수 없는 경우(시가 진입: D+1일 시가가 신호일 종가 × (1 + LIMIT_UP_GAP) 이상,
  종가 진입: D일 상한가 또는 등락률이 LIMIT_UP_GAP 이상)는 체결 불가로 처리.
- 뉴스: 과거 기사를 충분히 받을 수 없어 제외한다. 뉴스·공시 점수에는 공시만 반영된다.
- 종목 목록은 현재 상장 종목 기준이라 그사이 상장폐지된 종목은 빠져 있다(생존 편향).
"""
from __future__ import annotations

import datetime as dt
import pickle
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, data_sources, indicators, screener, sentiment
from .scoring import evaluate

CACHE_DIR = Path("cache")
# 예측력(IC)을 볼 영역. 뉴스는 백테스트에서 상수라 제외한다.
COMPONENTS = ["total", "volume", "flow", "disclosure", "technical"]


@dataclass
class BacktestResult:
    rows: pd.DataFrame            # 날짜×후보 종목별 점수와 보유기간별 수익률
    index: dict                   # 지수명 → 일봉
    calendar: list                # 거래일
    signal_dates: list
    params: dict


# ── 데이터 준비 (캐시) ─────────────────────────────────────────

def _fetch_cached(name: str, keys: list, fn, workers: int, label: str) -> dict:
    """keys 각각에 fn을 병렬 적용. 같은 날 다시 돌리면 cache/에서 읽는다(실패한 키만 재시도)."""
    path = CACHE_DIR / f"{name}.pkl"
    data = pickle.loads(path.read_bytes()) if path.exists() else {}
    missing = [k for k in keys if k not in data]
    if missing:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(fn, k): k for k in missing}
            for i, fut in enumerate(as_completed(futures), 1):
                try:
                    data[futures[fut]] = fut.result()
                except Exception:
                    pass
                if i % 25 == 0 or i == len(futures):
                    print(f"\r    {label} {i}/{len(futures)}", end="", flush=True)
        print()
        CACHE_DIR.mkdir(exist_ok=True)
        path.write_bytes(pickle.dumps(data))
    else:
        print(f"    {label}: 캐시 사용 ({len(data)}건)")
    return data


def _clear_old_cache(stamp: str) -> None:
    if CACHE_DIR.exists():
        for p in CACHE_DIR.glob("*.pkl"):
            if not p.name.startswith(stamp):
                p.unlink()


def _trading_calendar(now: dt.datetime, start: dt.date) -> tuple[list, dict]:
    index = {name: data_sources.fetch_index_daily(name, start, now.date()) for name in ("KOSPI", "KOSDAQ")}
    calendar = list(index["KOSPI"]["date"])
    market_closed = now.time() >= dt.time(15, 30)
    if calendar and calendar[-1] == now.date() and not market_closed:   # 장중이면 오늘 봉은 미완성
        calendar = calendar[:-1]
    return calendar, {k: v.set_index("date") for k, v in index.items()}


# ── 실행 ──────────────────────────────────────────────────────

def is_fillable(entry: str, price: float, signal_close: float, tech: dict) -> bool:
    """상한가에 걸리지 않고 살 수 있었는지 판정한다. signal_close는 0보다 커야 한다.

    시가 진입(entry="open"): price(D+1 시가)가 0보다 크고 signal_close × (1 + LIMIT_UP_GAP)보다 작으면 체결.
    price가 NaN(D+1 시세 없음)이거나 0 이하면 체결 불가. tech는 보지 않는다.
    갭 비율(price / signal_close - 1)로 비교하면 부동소수 오차로 갭이 정확히 LIMIT_UP_GAP인 가격을
    체결 가능으로 오판할 수 있어 가격으로 비교한다.
    그 밖의 entry(종가 진입): tech(evaluate()가 보정한 신호일 지표)의 limit_up이 거짓이고
    change가 LIMIT_UP_GAP 미만이면 체결. change가 NaN이면 체결 불가. price·signal_close는 보지 않는다.
    """
    if entry == "open":
        return bool(price > 0 and price < signal_close * (1 + config.LIMIT_UP_GAP))
    return bool(not tech["limit_up"] and tech["change"] < config.LIMIT_UP_GAP)


def run(days: int = 60, top: int = 10, holds: tuple = (1, 3, 5), pool: int = config.CANDIDATE_POOL,
        market: str = "ALL", min_value: float = config.MIN_TRADING_VALUE,
        cost: float = config.ROUND_TRIP_COST_PCT / 100,
        entry: str = "open", workers: int = 8, refresh: bool = False) -> BacktestResult:
    now = data_sources.now_kst()
    stamp = now.strftime("%Y%m%d")
    if refresh and CACHE_DIR.exists():
        stamp_files = list(CACHE_DIR.glob(f"{stamp}*.pkl"))
        for p in stamp_files:
            p.unlink()
    _clear_old_cache(stamp)

    max_hold = max(holds)
    span = int((days + max_hold) * 1.6) + config.HISTORY_DAYS
    start = now.date() - dt.timedelta(days=span)

    print("1/4 거래일·종목 목록 준비 중...")
    calendar, index = _trading_calendar(now, start)
    if len(calendar) < days + max_hold + 70:
        raise ValueError("기간이 너무 깁니다. --days 값을 줄이세요.")
    signal_dates = calendar[-(days + max_hold):-max_hold]
    universe = screener.static_filter(data_sources.load_universe(), market)
    universe = universe[universe["Close"] > 0]
    names = universe.set_index("Code")["Name"].to_dict()
    markets = universe.set_index("Code")["Market"].to_dict()
    shares = (universe.set_index("Code")["Marcap"] / universe.set_index("Code")["Close"]).to_dict()
    print(f"    신호일 {signal_dates[0]} ~ {signal_dates[-1]} ({len(signal_dates)}거래일), 대상 {len(universe)}종목")

    print("2/4 전 종목 일봉 수집 중...")
    ohlcv = _fetch_cached(f"{stamp}_ohlcv_{market}_{start:%Y%m%d}", list(universe["Code"]),
                          lambda c: data_sources.fetch_daily(c, span, now.date()), workers, "일봉")
    ohlcv = {c: df for c, df in ohlcv.items() if len(df)}
    panel = {col: pd.DataFrame({c: df.set_index("date")[col] for c, df in ohlcv.items()})
             for col in ("open", "close", "volume")}

    # 날짜별 후보: 그날 시세로 실시간 추천과 같은 필터·후보 선정 규칙 적용
    pools = {}
    for d in signal_dates:
        if d not in panel["close"].index:
            continue
        snap = pd.DataFrame({"Close": panel["close"].loc[d], "Volume": panel["volume"].loc[d]}).dropna()
        snap["Code"] = snap.index
        snap["Amount"] = snap["Close"] * snap["Volume"]
        snap["Marcap"] = snap["Code"].map(shares) * snap["Close"]
        pools[d] = list(screener.candidate_pool(screener.liquidity_filter(snap, min_value), pool)["Code"])
    candidates = sorted({c for codes in pools.values() for c in codes})

    print(f"3/4 후보 {len(candidates)}종목의 수급·공시 이력 수집 중...")
    since = signal_dates[0] - dt.timedelta(days=10)
    flows = _fetch_cached(f"{stamp}_flows_{since:%Y%m%d}", candidates,
                          lambda c: data_sources.fetch_investor_history(c, since), workers, "수급")
    discs = _fetch_cached(f"{stamp}_disc_{since:%Y%m%d}", candidates,
                          lambda c: data_sources.fetch_disclosure_history(c, since), workers, "공시")

    print("4/4 날짜별 점수 계산 및 수익률 측정 중...")
    frames = {c: indicators.frame(ohlcv[c], config.FLOW_DAYS).set_index("date") for c in candidates}
    pos = {d: i for i, d in enumerate(calendar)}
    rows = []
    for d in signal_dates:
        i = pos[d]
        as_of = dt.datetime.combine(d, dt.time(23, 59), tzinfo=data_sources.KST)
        for code in pools.get(d, []):
            f = frames[code]
            if d not in f.index or f.index.get_loc(d) + 1 < config.MIN_HISTORY_BARS:
                continue
            t = f.loc[d].to_dict()
            t["date"] = d
            trend = [x for x in flows.get(code, []) if x["date"] <= d]
            disc_items = [x for x in discs.get(code, []) if x["datetime"].date() <= d]
            rec = evaluate(code, names[code], markets[code], shares[code] * t["close"], t, trend,
                           sentiment.analyze_news([], as_of, config.NEWS_DAYS, names[code]),
                           sentiment.analyze_disclosures(disc_items, as_of, config.DISCLOSURE_DAYS))

            if entry == "open":
                price = panel["open"][code].get(calendar[i + 1], np.nan)
            else:
                price = t["close"]
            fillable = is_fillable(entry, price, t["close"], rec.tech)
            row = {"date": d, "code": code, "name": rec.name, "market": rec.market,
                   "total": rec.total, **rec.points, "penalty": rec.penalty,
                   **{f"s_{k}": v for k, v in rec.scores.items()},          # 가중치 재조정용 원점수(0~1)
                   "change": rec.tech["change"], "vol_ratio": rec.tech["vol_ratio"], "rsi": rec.tech["rsi"],
                   "entry": price, "fillable": fillable, "reasons": " / ".join(rec.reasons[:3])}
            for h in holds:
                exit_ = panel["close"][code].get(calendar[i + h], np.nan)
                row[f"ret_{h}"] = exit_ / price - 1 - cost if fillable and exit_ > 0 else np.nan
            rows.append(row)

    df = pd.DataFrame(rows)
    df["rank"] = df.groupby("date")["total"].rank(ascending=False, method="first")
    df["picked"] = (df["rank"] <= top) & df["fillable"]
    params = {"days": len(signal_dates), "top": top, "holds": list(holds), "pool": pool, "market": market,
              "min_value": min_value, "cost": cost, "entry": entry,
              "candidates": len(candidates), "universe": len(universe)}
    return BacktestResult(df, index, calendar, signal_dates, params)


# ── 성과 집계 ──────────────────────────────────────────────────

def _index_returns(res: BacktestResult, name: str, h: int) -> pd.Series:
    """전략과 같은 진입·청산 시점의 지수 수익률(비용 없음)."""
    idx = res.index[name]
    pos = {d: i for i, d in enumerate(res.calendar)}
    out = {}
    for d in res.signal_dates:
        i = pos[d]
        if res.params["entry"] == "open":
            start = idx.at[res.calendar[i + 1], "open"]
        else:
            start = idx.at[d, "close"]
        out[d] = idx.at[res.calendar[i + h], "close"] / start - 1
    return pd.Series(out)


def summarize(res: BacktestResult) -> dict:
    df = res.rows
    filled = df[df["fillable"]]
    picks = df[df["picked"]]
    summary = {"holds": {}, "quintiles": {}, "ic": {}}

    for h in res.params["holds"]:
        col = f"ret_{h}"
        daily_pick = picks.groupby("date")[col].mean()
        daily_pool = filled.groupby("date")[col].mean()
        kospi = _index_returns(res, "KOSPI", h)
        kosdaq = _index_returns(res, "KOSDAQ", h)
        summary["holds"][h] = {
            "trades": int(picks[col].notna().sum()),
            "avg": daily_pick.mean(),
            "avg_gross": daily_pick.mean() + res.params["cost"],
            "median": picks[col].median(),
            "win_rate": (picks[col] > 0).mean(),
            "pool_avg": daily_pool.mean(),
            "kospi_avg": kospi.mean(),
            "kosdaq_avg": kosdaq.mean(),
            "excess": daily_pick.mean() - daily_pool.mean(),
            "beat_pool_days": (daily_pick > daily_pool.reindex(daily_pick.index)).mean(),
        }

        # 점수 5분위: 날짜별로 점수 순위를 매겨 5개 그룹으로 나눈 뒤 그룹별 평균 수익률
        q = filled.dropna(subset=[col]).copy()
        q["q"] = q.groupby("date")["total"].transform(
            lambda s: pd.qcut(s.rank(method="first"), 5, labels=False) + 1 if len(s) >= 5
            else pd.Series(np.nan, index=s.index))
        summary["quintiles"][h] = q.groupby(["date", "q"])[col].mean().groupby("q").mean()

        # 영역별 IC: 날짜마다 (신호 순위, 수익률 순위) 상관계수를 구해 평균.
        # 영역은 가중치와 무관한 원신호(s_*)로 본다 → 음수면 '신호가 강할수록 수익이 나빴다'
        ic = {}
        for comp in COMPONENTS:
            sig = comp if comp == "total" else f"s_{comp}"
            per_day = q.groupby("date")[[sig, col]].apply(lambda g: g[sig].rank().corr(g[col].rank()))
            per_day = per_day.dropna()
            t_stat = per_day.mean() / per_day.std() * np.sqrt(len(per_day)) if per_day.std() > 0 else np.nan
            ic[comp] = {"ic": per_day.mean(), "t": t_stat, "hit": (per_day > 0).mean()}
        summary["ic"][h] = ic

    # 가장 짧은 보유기간 기준 누적 수익 곡선. 보유기간이 겹치지 않도록 h일마다 전액 교체한다.
    h1 = res.params["holds"][0]
    col = f"ret_{h1}"
    steps = res.signal_dates[::h1]
    curve = pd.DataFrame({
        "전략(상위 종목)": picks.groupby("date")[col].mean(),
        "후보 전체 평균": filled.groupby("date")[col].mean(),
        "코스피": _index_returns(res, "KOSPI", h1),
        "코스닥": _index_returns(res, "KOSDAQ", h1),
    }).reindex(steps).fillna(0)
    equity = (1 + curve).cumprod()
    summary["equity"] = equity
    summary["equity_hold"] = h1
    strat = equity.iloc[:, 0]
    summary["mdd"] = float((strat / strat.cummax() - 1).min())
    return summary
