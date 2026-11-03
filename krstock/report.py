"""추천 결과를 콘솔·CSV·HTML로 출력."""
from __future__ import annotations

import csv
import html
from pathlib import Path

from . import config
from .scoring import Recommendation, fmt_krw

LABELS = {"volume": "거래량", "flow": "수급", "news": "뉴스", "disclosure": "공시", "technical": "추세"}
REVERSE_LABELS = {"volume": "거래량 안정", "technical": "과열 아님"}


def _active() -> list[str]:
    """점수에 반영되는(가중치 ≠ 0) 영역."""
    return [k for k, w in config.WEIGHTS.items() if w != 0]


def label(k: str) -> str:
    """영역 이름. 역방향(음수 가중치) 영역은 뒤집힌 의미로 부른다."""
    if config.WEIGHTS[k] < 0:
        return REVERSE_LABELS.get(k, f"{LABELS[k]}(역)")
    return LABELS[k]
DISCLAIMER = ("본 결과는 공개 데이터를 규칙에 따라 점수화한 참고 자료이며 투자 권유가 아닙니다. "
              "투자 판단과 손실 책임은 투자자 본인에게 있습니다.")


def _market_line(indices: list) -> str:
    return "   ".join(f"{i['name']} {i['close']:,.2f} ({i['change']:+.2f}%)" for i in indices if i)


def _market_alert(indices: list) -> str:
    dropped = [i["name"] for i in indices if i and i["change"] <= config.MARKET_DROP_ALERT]
    if not dropped:
        return ""
    return f"{'·'.join(dropped)} 지수가 크게 하락한 날입니다. 개별 종목 신호보다 시장 리스크가 클 수 있으니 분할 매수 등 보수적으로 접근하세요."


def print_console(recs: list[Recommendation], meta: dict) -> None:
    bar = "═" * 72
    print(f"\n{bar}")
    print(f" 국내 주식 추천 TOP {len(recs)}  |  데이터 기준 {meta['basis_date']}  |  생성 {meta['generated']}")
    if meta["indices"]:
        print(f" {_market_line(meta['indices'])}")
    alert = _market_alert(meta["indices"])
    if alert:
        print(f" ! {alert}")
    print(f" 시세 출처 {meta.get('source', '-')} · 뉴스 판단 {meta.get('news_analyzer', '-')}"
          f" · 분석 후보 {meta['analyzed']}종목 (필터 통과 {meta['filtered']}종목)")
    print(bar)
    for rank, r in enumerate(recs, 1):
        t = r.tech
        p = r.points
        print(f"\n {rank:>2}위  {r.name} ({r.code}) {r.market}   총점 {r.total:.1f}"
              + (f"  (감점 -{r.deduction:.0f})" if r.deduction else ""))
        print(f"      종가 {t['close']:,.0f}원 ({t['change']:+.2%})  "
              f"거래대금 {fmt_krw(t['close'] * t['volume'])}  시총 {fmt_krw(r.marcap)}  RSI {t['rsi']:.0f}")
        print("      " + " | ".join(f"{label(k)} {p[k]:.1f}/{abs(config.WEIGHTS[k]):g}" for k in _active()))
        for reason in r.reasons:
            print(f"      + {reason}")
        for warning in r.warnings:
            print(f"      ! {warning}")
        for note in r.notes:
            print(f"      · 참고: {note}")
    print(f"\n{bar}\n ※ {DISCLAIMER}\n{bar}")


def save_csv(recs: list[Recommendation], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:   # 엑셀 한글 깨짐 방지
        w = csv.writer(f)
        w.writerow(["순위", "종목코드", "종목명", "시장", "총점"] + [label(k) for k in config.WEIGHTS]
                   + ["감점", "종가", "등락률(%)", "거래량배수", "RSI", "외국인순매수(원)", "기관순매수(원)",
                      "추천근거", "주의사항", "참고"])
        for rank, r in enumerate(recs, 1):
            t, p = r.tech, r.points
            w.writerow([rank, r.code, r.name, r.market, round(r.total, 1)]
                       + [round(p[k], 1) for k in config.WEIGHTS]
                       + [round(r.deduction, 1),
                          int(t["close"]), round(t["change"] * 100, 2), round(t["vol_ratio"], 2),
                          round(t["rsi"], 1), int(r.flow.get("foreign", 0)), int(r.flow.get("institution", 0)),
                          " / ".join(r.reasons), " / ".join(r.warnings), " / ".join(r.notes)])


# ── HTML ──────────────────────────────────────────────────────

_CSS = """
:root { --bg:#f6f7f9; --card:#fff; --text:#1b1f24; --muted:#667085; --line:#e4e7ec;
        --up:#d92d20; --down:#1f6feb; --accent:#4f46e5; --warn:#b54708; --warn-bg:#fffaeb; --good-bg:#f0fdf4; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#0f1115; --card:#181b21; --text:#e6e8eb; --muted:#98a2b3; --line:#2a2f37;
          --up:#ff6b5e; --down:#5b9dff; --accent:#8b8cf8; --warn:#fdb022; --warn-bg:#2b2111; --good-bg:#12261a; }
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--text);
       font:15px/1.55 "Pretendard","Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif; }
.wrap { max-width:980px; margin:0 auto; padding:28px 16px 48px; }
h1 { font-size:24px; margin:0 0 4px; }
.sub { color:var(--muted); font-size:13px; }
.market { display:flex; gap:16px; flex-wrap:wrap; margin:14px 0 22px; font-size:14px; }
.market b { font-variant-numeric:tabular-nums; }
.up { color:var(--up); } .down { color:var(--down); }
table { width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line);
        border-radius:12px; overflow:hidden; font-size:14px; margin-bottom:28px; }
th, td { padding:9px 10px; border-bottom:1px solid var(--line); text-align:right; white-space:nowrap; }
th { color:var(--muted); font-weight:600; font-size:12px; }
td.l, th.l { text-align:left; } tr:last-child td { border-bottom:none; }
.tbl { overflow-x:auto; }
.card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:18px 20px; margin-bottom:16px; }
.head { display:flex; justify-content:space-between; align-items:baseline; gap:12px; flex-wrap:wrap; }
.name { font-size:19px; font-weight:700; } .name a { color:inherit; text-decoration:none; }
.name small { color:var(--muted); font-weight:500; font-size:13px; margin-left:6px; }
.rank { display:inline-block; min-width:28px; color:var(--accent); font-weight:800; }
.total { font-size:26px; font-weight:800; font-variant-numeric:tabular-nums; }
.total small { font-size:13px; color:var(--muted); font-weight:500; }
.facts { color:var(--muted); font-size:13px; margin:4px 0 12px; font-variant-numeric:tabular-nums; }
.bars { display:grid; grid-template-columns:repeat(auto-fit,minmax(110px,1fr)); gap:10px; margin-bottom:12px; }
li.n { color:var(--muted); } li.n::before { content:"·"; position:absolute; left:8px; }
.bar label { font-size:12px; color:var(--muted); display:flex; justify-content:space-between; }
.track { height:6px; background:var(--line); border-radius:3px; overflow:hidden; margin-top:3px; }
.fill { height:100%; background:var(--accent); }
ul { margin:6px 0; padding-left:0; list-style:none; }
li { padding:3px 0 3px 22px; position:relative; font-size:14px; }
li.r::before { content:"+"; position:absolute; left:6px; color:var(--up); font-weight:700; }
li.w { color:var(--warn); } li.w::before { content:"!"; position:absolute; left:8px; font-weight:800; }
details { margin-top:8px; font-size:13px; } summary { cursor:pointer; color:var(--muted); }
.news a { color:var(--text); } .news span { color:var(--muted); margin-left:6px; }
.news .why { color:var(--muted); font-size:12px; margin-top:2px; }
.tag { display:inline-block; font-size:11px; padding:0 6px; border-radius:6px; margin-right:6px; }
.tag.p { background:var(--good-bg); color:var(--up); } .tag.n { background:var(--warn-bg); color:var(--down); }
.disc { margin-top:28px; padding:14px 16px; border-radius:10px; background:var(--warn-bg); color:var(--warn); font-size:13px; }
"""


def _cls(v: float) -> str:
    return "up" if v > 0 else "down" if v < 0 else ""


def _card(rank: int, r: Recommendation) -> str:
    e = html.escape
    t, p = r.tech, r.points
    bars = "".join(
        f'<div class="bar"><label><span>{label(k)}</span><span>{p[k]:.1f}/{abs(config.WEIGHTS[k]):g}</span></label>'
        f'<div class="track"><div class="fill" style="width:{p[k] / abs(config.WEIGHTS[k]) * 100:.0f}%"></div></div></div>'
        for k in _active())
    items = "".join(f'<li class="r">{e(x)}</li>' for x in r.reasons)
    items += "".join(f'<li class="w">{e(x)}</li>' for x in r.warnings)
    items += "".join(f'<li class="n">참고: {e(x)}</li>' for x in r.notes)

    def tag(score: float) -> str:
        if score >= 1:
            return '<span class="tag p">호재</span>'
        if score <= -1:
            return '<span class="tag n">악재</span>'
        return ""

    news = "".join(
        f'<li class="news">{tag(n["score"])}<a href="{e(n["url"])}" target="_blank" rel="noopener">{e(n["title"])}</a>'
        f'<span>{e(n["office"])} · {n["datetime"]:%m/%d %H:%M}</span>'
        + (f'<div class="why">AI 판단 {n["score"]:+.0f}: {e(n["reason"])}</div>' if n.get("reason") else "")
        + "</li>" for n in r.news)
    discs = "".join(
        f'<li class="news">{tag(d["score"])}{e(d["title"])}<span>{d["datetime"]:%m/%d %H:%M}</span></li>'
        for d in r.disclosures)
    extra = ""
    if news:
        extra += f"<details><summary>최근 뉴스 {len(r.news)}건</summary><ul>{news}</ul></details>"
    if discs:
        extra += f"<details><summary>최근 공시 {len(r.disclosures)}건</summary><ul>{discs}</ul></details>"
    penalty = f" <small>(감점 -{r.deduction:.0f})</small>" if r.deduction else ""
    return f"""
<div class="card">
  <div class="head">
    <div class="name"><span class="rank">{rank}</span>
      <a href="https://finance.naver.com/item/main.naver?code={r.code}" target="_blank" rel="noopener">{e(r.name)}</a>
      <small>{r.code} · {r.market}</small></div>
    <div class="total">{r.total:.1f}<small> / 100</small>{penalty}</div>
  </div>
  <div class="facts">종가 {t['close']:,.0f}원 <span class="{_cls(t['change'])}">({t['change']:+.2%})</span>
    · 거래대금 {fmt_krw(t['close'] * t['volume'])} · 시총 {fmt_krw(r.marcap)}
    · 거래량 {t['vol_ratio']:.1f}배 · RSI {t['rsi']:.0f}</div>
  <div class="bars">{bars}</div>
  <ul>{items}</ul>
  {extra}
</div>"""


def _refresh_note(sec: int) -> str:
    if not sec:
        return ""
    return f" · {sec // 60}분마다 자동 갱신" if sec >= 60 else f" · {sec}초마다 자동 갱신"


def save_html(recs: list[Recommendation], meta: dict, path: Path, refresh_sec: int = 0) -> None:
    """refresh_sec > 0이면 브라우저가 그 간격으로 페이지를 다시 읽는다(감시 모드)."""
    e = html.escape
    market = "".join(
        f'<span>{e(i["name"])} <b>{i["close"]:,.2f}</b> <span class="{_cls(i["change"])}">({i["change"]:+.2f}%)</span></span>'
        for i in meta["indices"] if i)
    rows = "".join(
        f'<tr><td class="l">{rank}</td><td class="l">{e(r.name)} <span class="sub">{r.code}</span></td>'
        f'<td><b>{r.total:.1f}</b></td>'
        + "".join(f"<td>{r.points[k]:.1f}</td>" for k in _active())
        + f'<td class="{_cls(r.tech["change"])}">{r.tech["change"]:+.2%}</td>'
        f'<td>{r.tech["vol_ratio"]:.1f}배</td></tr>'
        for rank, r in enumerate(recs, 1))
    head = "".join(f"<th>{label(k)}</th>" for k in _active())
    cards = "".join(_card(rank, r) for rank, r in enumerate(recs, 1))
    alert = _market_alert(meta["indices"])
    alert_html = f'<div class="disc" style="margin:0 0 20px">! {e(alert)}</div>' if alert else ""
    doc = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{f'<meta http-equiv="refresh" content="{refresh_sec}">' if refresh_sec else ''}
<title>국내 주식 추천 {meta['basis_date']}</title>
<style>{_CSS}</style></head>
<body><div class="wrap">
<h1>국내 주식 추천 TOP {len(recs)}</h1>
<div class="sub">데이터 기준 {meta['basis_date']} · 생성 {meta['generated']} · 시세 출처 {e(meta.get('source', '-'))}
 · 뉴스 판단 {e(meta.get('news_analyzer', '-'))}
 · 분석 {meta['analyzed']}종목 / 필터 통과 {meta['filtered']}종목{_refresh_note(refresh_sec)}</div>
<div class="market">{market}</div>
{alert_html}
<div class="tbl"><table>
<tr><th class="l">순위</th><th class="l">종목</th><th>총점</th>{head}<th>등락률</th><th>거래량</th></tr>
{rows}
</table></div>
{cards}
<div class="disc">※ {DISCLAIMER}</div>
</div></body></html>"""
    path.write_text(doc, encoding="utf-8")
