"""시세·수급·뉴스·공시 데이터 수집.

API 키 없이 쓸 수 있는 공개 데이터만 사용한다.
- 전 종목 시세 스냅샷: FinanceDataReader (실패 시 네이버 증권 순위 API)
- 일봉 OHLCV: 네이버 금융 차트 API (api.finance.naver.com/siseJson)
- 외국인·기관 순매매, 뉴스, 공시: 네이버 증권 모바일 API (m.stock.naver.com/api)
네이버 API는 비공식이라 사이트 개편 시 응답 형식이 바뀔 수 있다.
"""
from __future__ import annotations

import ast
import datetime as dt
import html
import time

import pandas as pd
import requests

KST = dt.timezone(dt.timedelta(hours=9))

_session = requests.Session()
_session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Referer": "https://m.stock.naver.com/",
})


def _get(url: str, params: dict | None = None, retries: int = 3) -> requests.Response:
    for attempt in range(retries):
        try:
            resp = _session.get(url, params=params, timeout=10)
            resp.raise_for_status()
            return resp
        except requests.RequestException:
            if attempt == retries - 1:
                raise
            time.sleep(0.7 * (attempt + 1))
    raise RuntimeError("unreachable")


def _num(text) -> float:
    """'+1,289,652' / '-3.06' / '46.15%' 같은 문자열을 숫자로."""
    if text is None:
        return 0.0
    if isinstance(text, (int, float)):
        return float(text)
    cleaned = str(text).replace(",", "").replace("%", "").replace("+", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def now_kst() -> dt.datetime:
    return dt.datetime.now(KST)


def session_progress(last_bar_date: dt.date, now: dt.datetime | None = None) -> float:
    """오늘 정규장(09:00~15:30) 진행률. 마지막 일봉이 오늘 장중 봉이 아니면 1."""
    now = now or now_kst()
    if last_bar_date != now.date():
        return 1.0
    open_ = now.replace(hour=9, minute=0, second=0, microsecond=0)
    close = now.replace(hour=15, minute=30, second=0, microsecond=0)
    if now >= close:
        return 1.0
    elapsed = (now - open_).total_seconds() / (close - open_).total_seconds()
    return min(max(elapsed, 0.05), 1.0)


# ── 전 종목 스냅샷 ──────────────────────────────────────────────

UNIVERSE_COLUMNS = ["Code", "Name", "Market", "Dept", "Close", "ChangeRatio",
                    "Volume", "Amount", "Marcap"]


def load_universe() -> pd.DataFrame:
    """KOSPI·KOSDAQ 전 종목의 최근 시세(장중이면 현재가, 장 마감 후면 종가)."""
    try:
        import FinanceDataReader as fdr
        df = fdr.StockListing("KRX")
        df = df.rename(columns={"ChagesRatio": "ChangeRatio"})
        df["Market"] = df["Market"].replace({"KOSDAQ GLOBAL": "KOSDAQ"})
        df["Dept"] = df["Dept"].fillna("")
        return df[UNIVERSE_COLUMNS]
    except Exception as exc:  # FDR 쪽 KRX 엔드포인트가 막히는 경우 대비
        print(f"  [안내] FinanceDataReader 조회 실패({exc.__class__.__name__}) → 네이버 증권으로 대체")
        return _naver_universe()


def load_universe_kis(client) -> pd.DataFrame:
    """한국투자증권 실시간 거래량 순위(거래대금·회전율·거래 증가율 등 5종 × 30종목)로 만든 종목 목록.

    장중에는 모든 값이 같은 시점의 실시간 값이라 서로 비교할 수 있다. 시장·소속부(관리종목 등)
    정보는 전 종목 목록에서 가져오고, 목록에 없는 종목(ETF 등)은 뺀다.
    """
    from .kis import RANK_SORTS
    rows = {}
    for sort in RANK_SORTS:
        for r in client.volume_rank(sort):
            rows.setdefault(r["code"], r)
    listing = load_universe().set_index("Code")[["Market", "Dept"]]
    df = pd.DataFrame([{
        "Code": r["code"], "Name": r["name"], "Close": r["price"], "ChangeRatio": r["change"] * 100,
        "Volume": r["volume"], "Amount": r["value"], "Marcap": r["shares"] * r["price"],
    } for r in rows.values()])
    df = df.join(listing, on="Code", how="inner")
    return df[UNIVERSE_COLUMNS]


def apply_live_quote(daily: pd.DataFrame, quote: dict, now: dt.datetime | None = None) -> bool:
    """실시간 시세로 오늘 일봉을 갱신(없으면 추가). 갱신했으면 True.

    주말, 장 시작 전(09:00 이전), 시세의 시고저종이 마지막 일봉과 같으면(휴장일) 건드리지 않는다.
    거래량은 출처마다 조금씩 달라 비교에 쓰지 않는다.
    """
    now = now or now_kst()
    if (quote["volume"] <= 0 or quote["price"] <= 0 or now.weekday() >= 5
            or now.time() < dt.time(9, 0)):
        return False
    bar = {"date": now.date(), "open": quote["open"], "high": quote["high"], "low": quote["low"],
           "close": quote["price"], "volume": quote["volume"]}
    last = daily.iloc[-1]
    if last["date"] == now.date():
        for col in ("open", "high", "low", "close", "volume"):
            daily.at[daily.index[-1], col] = bar[col]
        return True
    if all(last[c] == bar[c] for c in ("open", "high", "low", "close")):
        return False
    daily.loc[len(daily)] = {**bar, "foreign_ratio": last.get("foreign_ratio", 0)}
    return True


def _naver_universe() -> pd.DataFrame:
    rows = []
    for market in ("KOSPI", "KOSDAQ"):
        page = 1
        while True:
            data = _get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}",
                        {"page": page, "pageSize": 100}).json()
            stocks = data.get("stocks", [])
            for s in stocks:
                if s.get("stockEndType") != "stock":
                    continue
                rows.append({
                    "Code": s["itemCode"],
                    "Name": s["stockName"],
                    "Market": market,
                    "Dept": "",
                    "Close": _num(s["closePrice"]),
                    "ChangeRatio": _num(s["fluctuationsRatio"]),
                    "Volume": _num(s["accumulatedTradingVolume"]),
                    "Amount": _num(s["accumulatedTradingValue"]) * 1_000_000,  # 백만원 단위
                    "Marcap": _num(s["marketValue"]) * 100_000_000,            # 억원 단위
                })
            if len(stocks) < 100:
                break
            page += 1
    return pd.DataFrame(rows, columns=UNIVERSE_COLUMNS)


# ── 종목별 데이터 ──────────────────────────────────────────────

def fetch_daily(code: str, days: int, end: dt.date | None = None) -> pd.DataFrame:
    """일봉 OHLCV(수정주가). 오래된 날짜 → 최근 날짜 순."""
    end = end or now_kst().date()
    start = end - dt.timedelta(days=days)
    resp = _get("https://api.finance.naver.com/siseJson.naver", {
        "symbol": code, "requestType": 1, "timeframe": "day",
        "startTime": start.strftime("%Y%m%d"), "endTime": end.strftime("%Y%m%d"),
    })
    rows = ast.literal_eval(resp.text.strip())
    df = pd.DataFrame(rows[1:], columns=["date", "open", "high", "low", "close",
                                         "volume", "foreign_ratio"])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.date
    return df[df["volume"] > 0].reset_index(drop=True)


def fetch_investor_trend(code: str, days: int = 10, before: dt.date | None = None) -> list[dict]:
    """일별 외국인·기관·개인 순매수 수량과 공식 전일 대비 등락. 최근 날짜가 먼저.

    일봉 API의 종가 차이와 공식 등락(기준가 대비)이 다를 때가 있어, 등락률·상한가 여부는 여기 값을 쓴다.
    days는 최대 60. before를 주면 그 날짜 직전까지의 데이터를 준다.
    """
    params = {"pageSize": days}
    if before:
        params["bizdate"] = before.strftime("%Y%m%d")
    data = _get(f"https://m.stock.naver.com/api/stock/{code}/trend", params).json()
    return [{
        "date": dt.datetime.strptime(d["bizdate"], "%Y%m%d").date(),
        "foreign": _num(d.get("foreignerPureBuyQuant")),
        "institution": _num(d.get("organPureBuyQuant")),
        "individual": _num(d.get("individualPureBuyQuant")),
        "close": _num(d.get("closePrice")),
        "change_amount": _num(d.get("compareToPreviousClosePrice")),
        "limit_up": (d.get("compareToPreviousPrice") or {}).get("name") == "UPPER_LIMIT",
    } for d in data]


def fetch_investor_history(code: str, since: dt.date) -> list[dict]:
    """since 이후 전체 수급 이력(최근 날짜가 먼저). 60일씩 거슬러 올라가며 받는다."""
    rows = fetch_investor_trend(code, 60)
    while rows and rows[-1]["date"] > since:
        older = fetch_investor_trend(code, 60, before=rows[-1]["date"])
        if not older or older[0]["date"] >= rows[-1]["date"]:   # 더 과거 데이터가 없으면 중단
            break
        rows += older
    return rows


def fetch_index_daily(symbol: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    """KOSPI / KOSDAQ 지수 일봉."""
    resp = _get("https://api.finance.naver.com/siseJson.naver", {
        "symbol": symbol, "requestType": 1, "timeframe": "day",
        "startTime": start.strftime("%Y%m%d"), "endTime": end.strftime("%Y%m%d"),
    })
    rows = ast.literal_eval(resp.text.strip())
    df = pd.DataFrame([r[:5] for r in rows[1:]], columns=["date", "open", "high", "low", "close"])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.date
    return df


def fetch_news(code: str, count: int) -> list[dict]:
    """종목 관련 최신 뉴스(중복 제목 제거). 최근 기사가 먼저."""
    data = _get(f"https://m.stock.naver.com/api/news/stock/{code}",
                {"pageSize": count, "page": 1}).json()
    news, seen = [], set()
    for cluster in data:
        for item in cluster.get("items", []):
            title = html.unescape(item.get("titleFull") or item.get("title") or "").strip()
            if not title or title in seen:
                continue
            seen.add(title)
            news.append({
                "title": title,
                "body": html.unescape(item.get("body") or ""),
                "office": item.get("officeName", ""),
                "datetime": dt.datetime.strptime(item["datetime"], "%Y%m%d%H%M").replace(tzinfo=KST),
                "url": item.get("mobileNewsUrl")
                       or f"https://n.news.naver.com/mnews/article/{item['officeId']}/{item['articleId']}",
            })
    return news


def fetch_disclosures(code: str, count: int, page: int = 1) -> list[dict]:
    """최근 공시 제목 목록(KOSCOM 제공). 최근 공시가 먼저.

    시각은 일괄 처리 시각(대부분 06:5x)으로 보여 날짜만 믿을 만하다.
    """
    data = _get(f"https://m.stock.naver.com/api/stock/{code}/disclosure",
                {"pageSize": count, "page": page}).json()
    return [{
        "title": d["title"],
        "datetime": dt.datetime.fromisoformat(d["datetime"]).replace(tzinfo=KST),
    } for d in data]


def fetch_disclosure_history(code: str, since: dt.date, max_pages: int = 5) -> list[dict]:
    """since 이후 공시 전체. 100건씩 거슬러 올라가며 받는다."""
    rows: list[dict] = []
    for page in range(1, max_pages + 1):
        batch = fetch_disclosures(code, 100, page)
        rows += batch
        if len(batch) < 100 or batch[-1]["datetime"].date() < since:
            break
    return rows


def fetch_index(name: str) -> dict | None:
    """KOSPI / KOSDAQ 지수 현재값과 등락률."""
    try:
        d = _get(f"https://m.stock.naver.com/api/index/{name}/basic").json()
        return {"name": d.get("stockName", name), "close": _num(d["closePrice"]),
                "change": _num(d["fluctuationsRatio"])}
    except Exception:
        return None
