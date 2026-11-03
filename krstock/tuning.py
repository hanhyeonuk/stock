"""백테스트 결과로 영역별 가중치를 고른다.

과적합을 줄이는 장치
- 앞 기간(학습)에서만 가중치를 고르고, 뒤 기간(검증)에서는 한 번만 평가한다.
- 후보 가중치는 0~3 정수 비율의 작은 격자로 제한한다.
- 목표는 여러 보유기간 평균 초과수익(상위 종목 - 후보 전체 평균)이다. 한 보유기간에만 맞추지 않는다.
- 뉴스는 과거 기사가 없어 검증할 수 없으므로 튜닝 대상에서 빼고 현재 값을 유지한다.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

TUNED = ["volume", "flow", "disclosure", "technical"]
# 거래량·추세는 '강할수록 다음 날 되돌림'일 수 있어 음수(역방향) 가중치도 후보에 넣는다
GRID = {"volume": (-2, -1, 0, 1, 2), "flow": (0, 1, 2), "disclosure": (0, 1, 2, 3), "technical": (-2, -1, 0, 1, 2)}
PENALTY_SCALES = (0, 1, 2)


def rescore(rows: pd.DataFrame, weights: dict, penalty_scale: float) -> pd.Series:
    """저장된 원점수(s_*)로 총점을 다시 계산."""
    total = sum(rows[f"s_{k}"] * w for k, w in weights.items())
    return total - rows["penalty"] * penalty_scale


def to_points(ratio: dict, news_weight: float) -> dict:
    """격자 비율 → 실제 점수 가중치. 뉴스 몫을 뺀 나머지를 비율(절댓값 기준)대로 나눠 합계 100을 맞춘다."""
    budget = 100 - news_weight
    total = sum(abs(v) for v in ratio.values())
    return {k: round(budget * v / total, 1) for k, v in ratio.items()}


def evaluate(rows: pd.DataFrame, score: pd.Series, top: int, holds: list, with_ic: bool = True) -> dict:
    """점수로 매일 상위 top 종목을 샀을 때의 보유기간별 성과. with_ic=False면 빠르게(격자 탐색용)."""
    df = rows.assign(score=score)
    rank = df.groupby("date")["score"].rank(ascending=False, method="first")
    picks = df[(rank <= top) & df["fillable"]]
    filled = df[df["fillable"]]
    out = {}
    for h in holds:
        col = f"ret_{h}"
        daily_pick = picks.groupby("date")[col].mean()
        daily_pool = filled.groupby("date")[col].mean()
        out[h] = {"avg": daily_pick.mean(), "pool": daily_pool.mean(),
                  "excess": (daily_pick - daily_pool).mean(), "win": (picks[col] > 0).mean(),
                  "beat_days": (daily_pick > daily_pool.reindex(daily_pick.index)).mean()}
        if with_ic:
            ic = filled.dropna(subset=[col]).groupby("date")[["score", col]].apply(
                lambda g: g["score"].rank().corr(g[col].rank())).dropna()
            out[h]["ic"] = ic.mean()
            out[h]["ic_t"] = ic.mean() / ic.std() * np.sqrt(len(ic)) if ic.std() > 0 else np.nan
    out["objective"] = float(np.mean([out[h]["excess"] for h in holds]))
    return out


def component_ic(rows: pd.DataFrame, holds: list) -> dict:
    """영역별 원점수의 IC (평균, t값)."""
    out = {}
    for k in TUNED:
        out[k] = {}
        for h in holds:
            col = f"ret_{h}"
            sub = rows[rows["fillable"]].dropna(subset=[col])
            ic = sub.groupby("date")[[f"s_{k}", col]].apply(
                lambda g: g[f"s_{k}"].rank().corr(g[col].rank())).dropna()
            t = ic.mean() / ic.std() * np.sqrt(len(ic)) if ic.std() > 0 else np.nan
            out[k][h] = (ic.mean(), t)
    return out


def ic_weights(ic: dict, holds: list, news_weight: float, t_min: float = 2.0) -> dict:
    """학습 기간 IC에 비례한 가중치. 보유기간 평균 |t| < t_min인 영역은 0.

    상위 몇 종목의 수익률에 맞추는 격자 탐색보다 덜 흔들린다(과적합에 강함).
    """
    raw = {}
    for k in TUNED:
        mean_ic = np.mean([ic[k][h][0] for h in holds])
        mean_t = np.mean([ic[k][h][1] for h in holds])
        raw[k] = mean_ic if abs(mean_t) >= t_min else 0.0
    if not any(raw.values()):
        return {k: 0.0 for k in TUNED}
    return to_points(raw, news_weight)


def grid_search(rows: pd.DataFrame, top: int, holds: list, news_weight: float) -> list[dict]:
    """격자의 모든 조합을 평가해 목표값 순으로 정렬."""
    results = []
    for combo in itertools.product(*(GRID[k] for k in TUNED)):
        ratio = dict(zip(TUNED, combo))
        if not any(combo):
            continue
        weights = to_points(ratio, news_weight)
        for scale in PENALTY_SCALES:
            m = evaluate(rows, rescore(rows, weights, scale), top, holds, with_ic=False)
            results.append({"ratio": ratio, "weights": weights, "penalty_scale": scale, "metrics": m})
    # 같은 순위를 내는 조합(비율이 배수 관계)은 중복이므로 첫 번째만 남긴다
    seen, unique = set(), []
    for r in sorted(results, key=lambda r: -r["metrics"]["objective"]):
        key = (tuple(r["weights"].values()), r["penalty_scale"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique
