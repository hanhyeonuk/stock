"""국내 주식 추천 스크리너 실행 진입점.

사용 예:
    python main.py                      # KOSPI+KOSDAQ 상위 10종목
    python main.py --top 20 --market KOSDAQ
    python main.py --watch 5            # 장중 5분마다 실시간 갱신 (한국투자증권 키 필요)
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from krstock import config, data_sources, report, screener
from krstock.kis import KisClient, KisError
from krstock.news_ai import NewsAnalyzer
from krstock.scoring import analyze

MARKET_CLOSE = dt.time(15, 30)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="뉴스·공시·거래량·수급 기반 국내 주식 추천")
    p.add_argument("--top", type=int, default=10, help="추천 종목 수 (기본 10)")
    p.add_argument("--pool", type=int, default=config.CANDIDATE_POOL,
                   help=f"상세 분석할 후보 수 (기본 {config.CANDIDATE_POOL})")
    p.add_argument("--market", choices=["ALL", "KOSPI", "KOSDAQ"], default="ALL")
    p.add_argument("--min-value", type=float, default=config.MIN_TRADING_VALUE / 1e8,
                   help=f"최소 거래대금(억 원, 기본 {config.MIN_TRADING_VALUE / 1e8:g})")
    p.add_argument("--source", choices=["auto", "kis", "basic"], default="auto",
                   help="시세 출처. auto(기본): .env에 한국투자증권 키가 있으면 kis, 없으면 basic(FinanceDataReader·네이버)")
    p.add_argument("--news", choices=["auto", "claude", "keyword"], default=None,
                   help="뉴스 판단 방식. 기본은 config.py의 NEWS_ANALYZER(keyword, 무료). "
                        "auto: .env에 ANTHROPIC_API_KEY가 있으면 claude(유료)")
    p.add_argument("--watch", type=float, default=0, metavar="N",
                   help="N분마다 다시 분석해 리포트를 갱신. 장 마감(15:30) 후 자동 종료")
    p.add_argument("--workers", type=int, default=6, help="동시 요청 수 (기본 6)")
    p.add_argument("--out", default="output", help="결과 저장 폴더")
    p.add_argument("--no-html", action="store_true", help="HTML 리포트를 만들지 않음")
    p.add_argument("--open", action="store_true", help="완료 후 HTML 리포트를 브라우저로 열기")
    return p.parse_args()


def get_kis(source: str) -> KisClient | None:
    if source == "basic":
        return None
    client = KisClient.from_env()
    if client is None and source == "kis":
        raise SystemExit(".env에 KIS_APP_KEY, KIS_APP_SECRET을 넣어 주세요 (.env.example 참고)")
    return client


def get_news_ai(mode: str | None) -> NewsAnalyzer | None:
    """뉴스 판단기. keyword(기본)면 None → 무료 키워드 사전, Claude 호출 없음."""
    mode = mode or config.NEWS_ANALYZER
    if mode == "keyword":
        return None
    analyzer = NewsAnalyzer.from_env()
    if analyzer is None and mode == "claude":
        raise SystemExit(".env에 ANTHROPIC_API_KEY를 넣어 주세요 (.env.example 참고)")
    return analyzer


def run_once(args: argparse.Namespace, kis: KisClient | None, news_ai: NewsAnalyzer | None = None):
    """한 번 분석. (상위 종목, 전체 결과, 메타 정보)를 돌려준다. 결과가 없으면 None."""
    now = data_sources.now_kst()
    if news_ai:
        news_ai.reset_usage()
    print(f"\n[{now:%H:%M:%S}] 1/3 종목 시세 불러오는 중...")
    universe, source = None, "FinanceDataReader·네이버"
    if kis:
        try:
            universe = data_sources.load_universe_kis(kis)
            source = "한국투자증권 실시간"
            # 새벽(약 05:30)부터 장 시작 전까지는 순위가 새 날짜로 초기화돼 거래량이 모두 0이다
            if universe["Volume"].sum() <= 0:
                print("    [안내] 장 시작 전이라 실시간 순위가 비어 있어 전일 기준 데이터로 후보를 고릅니다.")
                universe, source = None, "FinanceDataReader·네이버 (장 시작 전)"
        except (KisError, OSError) as exc:
            print(f"    [안내] 한국투자증권 순위 조회 실패({exc}) → 기본 데이터로 대체")
            kis = None
    if universe is None:
        universe = data_sources.load_universe()
    filtered = screener.liquidity_filter(screener.static_filter(universe, args.market), args.min_value * 1e8)
    pool = screener.candidate_pool(filtered, args.pool)
    print(f"    출처 {source} · 전체 {len(universe)}종목 → 필터 통과 {len(filtered)}종목 → 상세 분석 {len(pool)}종목")

    print("    2/3 종목별 일봉·수급·뉴스·공시 분석 중...")
    recs, failed = [], []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = {ex.submit(analyze, row.Code, row.Name, row.Market, row.Marcap, now, kis, news_ai): row.Name
                   for row in pool.itertuples()}
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                rec = fut.result()
                if rec:
                    recs.append(rec)
            except Exception as exc:
                failed.append(f"{futures[fut]}({exc.__class__.__name__})")
            print(f"\r    {i}/{len(futures)} 완료", end="", flush=True)
    print()
    if failed:
        print(f"    [안내] 데이터 조회 실패로 제외: {', '.join(failed[:10])}"
              + (f" 외 {len(failed) - 10}건" if len(failed) > 10 else ""))
    if news_ai:
        print(f"    {news_ai.usage_line()}")
    if not recs:
        print("분석 결과가 없습니다. 네트워크 상태를 확인하세요.")
        return None

    print("    3/3 점수 집계 및 리포트 생성 중...")
    recs.sort(key=lambda r: r.total, reverse=True)
    basis = max(r.tech["date"] for r in recs)
    meta = {
        "basis_date": basis.strftime("%Y-%m-%d"),
        "generated": now.strftime("%Y-%m-%d %H:%M KST"),
        "source": source,
        "news_analyzer": news_ai.label if news_ai else "키워드 사전",
        "indices": [data_sources.fetch_index("KOSPI"), data_sources.fetch_index("KOSDAQ")],
        "analyzed": len(recs),
        "filtered": len(filtered),
        "now": now,
    }
    return recs[:args.top], recs, meta


def save(args, top, recs, meta, name: str, refresh_sec: int = 0) -> Path | None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / f"recommend_{name}.csv"
    report.save_csv(recs, csv_path)
    print(f"\n전체 분석 결과(CSV): {csv_path.resolve()}")
    if args.no_html:
        return None
    html_path = out / f"report_{name}.html"
    report.save_html(top, meta, html_path, refresh_sec)
    print(f"HTML 리포트:        {html_path.resolve()}")
    return html_path


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")   # 콘솔에 없는 특수문자가 있어도 중단되지 않게
    args = parse_args()
    kis = get_kis(args.source)
    news_ai = get_news_ai(args.news)
    print(f"뉴스 판단: {news_ai.label + ' (유료)' if news_ai else '키워드 사전 (무료)'}")

    if not args.watch:
        result = run_once(args, kis, news_ai)
        if result:
            top, recs, meta = result
            report.print_console(top, meta)
            html_path = save(args, top, recs, meta, meta["now"].strftime("%Y%m%d_%H%M"))
            if html_path and args.open:
                webbrowser.open(html_path.resolve().as_uri())
        return

    # 감시 모드: 같은 파일(report_live.html)을 계속 덮어쓰고, 열어 둔 브라우저는 자동 새로고침된다
    if not kis:
        print("[안내] 한국투자증권 키가 없어 지연될 수 있는 기본 데이터로 갱신합니다.")
    interval = args.watch * 60
    opened = False
    try:
        while True:
            started = time.monotonic()
            result = run_once(args, kis, news_ai)
            if result:
                top, recs, meta = result
                report.print_console(top, meta)
                html_path = save(args, top, recs, meta, "live", int(interval))
                if html_path and args.open and not opened:
                    webbrowser.open(html_path.resolve().as_uri())
                    opened = True
            now = data_sources.now_kst()
            if now.weekday() >= 5 or now.time() >= MARKET_CLOSE:
                print("\n장이 끝나 감시를 종료합니다.")
                break
            wait = max(0.0, interval - (time.monotonic() - started))
            print(f"\n다음 갱신 {(now + dt.timedelta(seconds=wait)):%H:%M:%S} (끝내려면 Ctrl+C)")
            time.sleep(wait)
    except KeyboardInterrupt:
        print("\n감시를 종료합니다.")


if __name__ == "__main__":
    main()
