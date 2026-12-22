"""가중치 튜닝: 앞 기간(학습)으로 가중치를 정하고, 뒤 기간(검증)으로 확인한다.

두 가지 방법을 비교한다.
- IC 비례(추천): 학습 기간에 통계적으로 확인된(|t|>=2) 영역만, 예측력(IC) 크기에 비례해 가중치를 준다.
- 격자 탐색(참고): 가중치 조합을 모두 시험해 학습 기간 초과수익이 가장 큰 조합. 과적합되기 쉽다.

사용 예:
    python tune.py                             # 학습 120거래일 → 검증 최근 60거래일
    python tune.py --train-days 90 --test-days 40
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from krstock import backtest, config, tuning

LABELS = {"volume": "거래량", "flow": "수급", "disclosure": "공시", "technical": "추세"}
ENTRY_LABELS = {"open": "다음 날 시가 매수", "close": "당일 종가 매수"}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="영역별 가중치를 과거 데이터로 정하고 다른 기간으로 검증")
    p.add_argument("--train-days", type=int, default=120, help="학습 기간(거래일, 기본 120)")
    p.add_argument("--test-days", type=int, default=60, help="검증 기간(거래일, 기본 60). 가장 최근 기간")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--hold", default="1,3,5", help="목표로 삼을 보유 거래일 수 (기본 1,3,5)")
    p.add_argument("--entry", choices=["open", "close"], default="open")
    p.add_argument("--cost", type=float, default=config.ROUND_TRIP_COST_PCT,
                   help=f"왕복 거래비용 %% (기본 {config.ROUND_TRIP_COST_PCT:g})")
    p.add_argument("--news-weight", type=float, default=config.WEIGHTS["news"],
                   help=f"뉴스 가중치(검증 불가라 고정, 기본 {config.WEIGHTS['news']:g}). 나머지 점수를 다른 영역에 나눈다")
    p.add_argument("--pool", type=int, default=config.CANDIDATE_POOL)
    p.add_argument("--market", choices=["ALL", "KOSPI", "KOSDAQ"], default="ALL")
    p.add_argument("--min-value", type=float, default=config.MIN_TRADING_VALUE / 1e8)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--out", default="output")
    return p.parse_args()


def pct(x: float) -> str:
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:+.2f}%"


def pp(x: float) -> str:
    return f"{x * 100:+.2f}%p"


def weights_line(w: dict) -> str:
    return "  ".join(f"{LABELS[k]} {w[k]:+g}" for k in tuning.TUNED)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    args = parse_args()
    holds = sorted({int(h) for h in args.hold.split(",") if h.strip()})

    res = backtest.run(days=args.train_days + args.test_days, top=args.top, holds=tuple(holds), pool=args.pool,
                       market=args.market, min_value=args.min_value * 1e8, cost=args.cost / 100,
                       entry=args.entry, workers=args.workers, refresh=args.refresh)
    dates = res.signal_dates
    # 학습 마지막 며칠의 수익률은 검증 기간 주가로 계산되므로, 보유기간만큼 비워 둔다
    train_dates = dates[:args.train_days - max(holds)]
    test_dates = dates[args.train_days:]
    rows = res.rows
    train = rows[rows["date"].isin(train_dates)]
    test = rows[rows["date"].isin(test_dates)]

    def run_eval(df, weights, scale):
        return tuning.evaluate(df, tuning.rescore(df, weights, scale), args.top, holds)

    print("\n가중치 계산 중...")
    ic_train, ic_test = tuning.component_ic(train, holds), tuning.component_ic(test, holds)
    candidates = {
        "기존": ({k: config.WEIGHTS[k] for k in tuning.TUNED}, config.PENALTY_SCALE),
        "IC 비례": (tuning.ic_weights(ic_train, holds, args.news_weight), 1.0),
    }
    grid = tuning.grid_search(train, args.top, holds, args.news_weight)
    candidates["격자 1위"] = (grid[0]["weights"], grid[0]["penalty_scale"])
    perf = {name: (run_eval(train, w, s), run_eval(test, w, s)) for name, (w, s) in candidates.items()}

    bar = "═" * 84
    print(f"\n{bar}")
    print(f" 가중치 튜닝 | 학습 {train_dates[0]} ~ {train_dates[-1]} ({len(train_dates)}거래일)"
          f" → 검증 {test_dates[0]} ~ {test_dates[-1]} ({len(test_dates)}거래일)")
    print(f" {ENTRY_LABELS[args.entry]} · 매일 상위 {args.top}종목 · 보유 {','.join(map(str, holds))}일 · 비용 {args.cost:.2f}%")
    print(bar)

    print("\n [1] 영역별 예측력(IC, 괄호는 t값) - 두 기간에서 같은 방향이면 믿을 만한 신호")
    head = "".join(f"{h}일".rjust(14) for h in holds)
    print(f"  {'영역':<6}{'학습' + head}   |{'검증' + head}")
    for k in tuning.TUNED:
        cells_tr = "".join(f"{ic_train[k][h][0]:+.3f}({ic_train[k][h][1]:+.1f})".rjust(14) for h in holds)
        cells_te = "".join(f"{ic_test[k][h][0]:+.3f}({ic_test[k][h][1]:+.1f})".rjust(14) for h in holds)
        print(f"  {LABELS[k]:<6}    {cells_tr}   |    {cells_te}")

    print("\n [2] 가중치 후보 (음수 = 그 신호가 강할수록 감점)")
    for name, (w, s) in candidates.items():
        print(f"  {name:<8}{weights_line(w)}   감점배수 {s:g}")

    print(f"\n [3] 성과 비교 - 초과수익 = 상위 {args.top}종목 - 후보 전체 평균 (거래당, 비용 차감 후)")
    print(f"  {'':<8}{'학습 초과':>10}  |" + "".join(f"{f'검증 {h}일':>18}" for h in holds) + f"{'검증 평균초과':>14}")
    for name, (tr, te) in perf.items():
        cells = "".join(f"{pct(te[h]['avg']):>9} ({pp(te[h]['excess'])})" for h in holds)
        print(f"  {name:<8}{pp(tr['objective']):>11}  |{cells}{pp(te['objective']):>14}")
    pool = perf["기존"][1]
    print(f"  {'후보 평균':<8}{'':>11}  |" + "".join(f"{pct(pool[h]['pool']):>18}" for h in holds))

    chosen = "IC 비례"
    tr, te = perf[chosen]
    base_te = perf["기존"][1]
    print("\n [결론]")
    if te["objective"] > base_te["objective"] and te["objective"] > 0:
        verdict = f"{chosen} 가중치가 검증 기간에서도 기존보다 좋았고 후보 평균도 이겼습니다. 적용을 권장합니다."
    elif te["objective"] > base_te["objective"]:
        verdict = f"{chosen} 가중치가 검증 기간에서 기존보다는 나았지만 후보 평균을 이기지 못했습니다. 효과는 제한적입니다."
    else:
        verdict = f"{chosen} 가중치가 검증 기간에서 개선되지 않았습니다. 적용을 권장하지 않습니다."
    print(f"  - {verdict}")
    if not all(te[h]["avg"] > 0 for h in holds):
        print("  - 다만 비용 차감 후 절대 수익률이 마이너스인 보유기간이 있습니다. "
              "후보군(거래대금·회전율 상위) 자체가 이 기간에 약했기 때문이며, 가중치만으로는 해결되지 않습니다.")
    weights = {**candidates[chosen][0], "news": args.news_weight}
    print("\n  추천 설정 (krstock/config.py):")
    print("    WEIGHTS = {" + ", ".join(f'"{k}": {weights[k]:g}' for k in config.WEIGHTS) + "}")
    print(f"    PENALTY_SCALE = {candidates[chosen][1]:g}")
    print(bar)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"tuning_{dates[-1]:%Y%m%d}_{args.entry}.json"
    path.write_text(json.dumps({
        "train": [str(train_dates[0]), str(train_dates[-1])], "test": [str(test_dates[0]), str(test_dates[-1])],
        "params": vars(args),
        "ic_train": ic_train, "ic_test": ic_test,
        "candidates": {name: {"weights": w, "penalty_scale": s, "train": perf[name][0], "test": perf[name][1]}
                       for name, (w, s) in candidates.items()},
        "recommended": {"weights": weights, "penalty_scale": candidates[chosen][1]},
        "verdict": verdict,
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\n결과(JSON): {path.resolve()}")


if __name__ == "__main__":
    main()
