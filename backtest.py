"""추천 로직 백테스트 실행 진입점.

사용 예:
    python backtest.py                         # 최근 60거래일, 다음 날 시가 매수
    python backtest.py --days 120 --hold 1,5
    python backtest.py --entry close           # 당일 종가 매수로 비교
"""
from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from krstock import backtest, backtest_report, config


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="추천 점수로 매일 상위 종목을 샀다면 어땠을지 과거 데이터로 검증")
    p.add_argument("--days", type=int, default=60, help="검증할 신호일 수(거래일, 기본 60)")
    p.add_argument("--top", type=int, default=10, help="매일 매수할 상위 종목 수 (기본 10)")
    p.add_argument("--hold", default="1,3,5", help="보유 거래일 수, 쉼표로 여러 개 (기본 1,3,5)")
    p.add_argument("--entry", choices=["open", "close"], default="open",
                   help="open: 다음 날 시가 매수(기본) / close: 신호 당일 종가 매수")
    p.add_argument("--cost", type=float, default=config.ROUND_TRIP_COST_PCT,
                   help=f"왕복 거래비용 %% (수수료+세금+슬리피지, 기본 {config.ROUND_TRIP_COST_PCT:g})")
    p.add_argument("--pool", type=int, default=config.CANDIDATE_POOL,
                   help=f"날짜별 후보 수 (기본 {config.CANDIDATE_POOL})")
    p.add_argument("--market", choices=["ALL", "KOSPI", "KOSDAQ"], default="ALL")
    p.add_argument("--min-value", type=float, default=config.MIN_TRADING_VALUE / 1e8,
                   help=f"최소 거래대금(억 원, 기본 {config.MIN_TRADING_VALUE / 1e8:g})")
    p.add_argument("--workers", type=int, default=8, help="동시 요청 수 (기본 8)")
    p.add_argument("--refresh", action="store_true", help="오늘 받아 둔 캐시를 지우고 새로 받기")
    p.add_argument("--out", default="output", help="결과 저장 폴더")
    p.add_argument("--no-html", action="store_true", help="HTML 리포트를 만들지 않음")
    p.add_argument("--open", action="store_true", help="완료 후 HTML 리포트를 브라우저로 열기")
    return p.parse_args()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    args = parse_args()
    holds = tuple(sorted({int(h) for h in args.hold.split(",") if h.strip()}))

    res = backtest.run(days=args.days, top=args.top, holds=holds, pool=args.pool, market=args.market,
                       min_value=args.min_value * 1e8, cost=args.cost / 100, entry=args.entry,
                       workers=args.workers, refresh=args.refresh)
    if res.rows.empty:
        print("검증할 데이터가 없습니다.")
        return
    summary = backtest.summarize(res)
    backtest_report.print_console(res, summary)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = f"{res.signal_dates[-1]:%Y%m%d}_{args.entry}_{args.days}d"
    csv_path = out / f"backtest_{stamp}.csv"
    backtest_report.save_csv(res, csv_path)
    print(f"\n날짜별 후보·선정 종목 전체(CSV): {csv_path.resolve()}")
    if not args.no_html:
        html_path = out / f"backtest_{stamp}.html"
        backtest_report.save_html(res, summary, html_path)
        print(f"HTML 리포트:                   {html_path.resolve()}")
        if args.open:
            webbrowser.open(html_path.resolve().as_uri())


if __name__ == "__main__":
    main()
