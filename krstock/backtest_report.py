"""백테스트 결과를 콘솔·CSV·HTML로 출력."""
from __future__ import annotations

import html
import json
import math
from pathlib import Path

import pandas as pd

from . import config
from .backtest import COMPONENTS, BacktestResult

COMP_LABELS = {"total": "총점", "volume": "거래량 급증", "flow": "수급", "disclosure": "공시", "technical": "추세"}
ENTRY_LABELS = {"open": "다음 날 시가 매수", "close": "당일 종가 매수"}
SERIES_VARS = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)"]
CAVEATS = [
    "뉴스 점수는 과거 기사를 받을 수 없어 제외했습니다(모든 종목에 같은 값). 실제 추천 점수와 이 부분이 다릅니다.",
    "현재 상장된 종목만 대상이라 기간 중 상장폐지된 종목이 빠져 있습니다(생존 편향).",
    "시가·종가에 그대로 체결된다고 가정했습니다. 실제로는 호가 차이만큼 더 불리할 수 있습니다.",
    "과거 성과가 미래 수익을 보장하지 않습니다. 기간이 짧을수록 우연의 영향이 큽니다.",
]


def _pct(x, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    return f"{x * 100:+.{digits}f}%"


def _verdict(t: float) -> str:
    if t is None or math.isnan(t):
        return "-"
    if t >= 2:
        return "유효"
    if t <= -2:
        return "역효과"
    return "불확실"


def _ic_cell(v: dict) -> str:
    return "-" if math.isnan(v["ic"]) else f"{v['ic']:+.3f} ({v['t']:+.1f})"


def _weight_fit(comp: str, t: float) -> str:
    """현재 가중치 방향이 신호의 실제 방향과 맞는지."""
    if comp == "total":
        return ""
    w = config.WEIGHTS[comp]
    if math.isnan(t) or abs(t) < 2:
        return f"{w:+g} (신호 불확실)" if w else "0"
    if (t > 0 and w > 0) or (t < 0 and w < 0):
        return f"{w:+g} (방향 맞음)"
    return f"{w:+g} (방향 확인 필요)"


def insights(res: BacktestResult, s: dict) -> list[str]:
    """결과를 사람이 읽을 문장으로."""
    p = res.params
    h0 = p["holds"][0]
    m = s["holds"][h0]
    out = []
    if m["excess"] > 0:
        out.append(f"{h0}일 보유 기준, 점수 상위 {p['top']}종목이 후보 전체 평균보다 거래당 {m['excess'] * 100:+.2f}%p 높았습니다.")
    else:
        out.append(f"{h0}일 보유 기준, 점수 상위 {p['top']}종목이 후보 전체 평균보다 거래당 {m['excess'] * 100:+.2f}%p 낮았습니다. "
                   "점수가 아직 오를 종목을 가려내지 못하고 있습니다.")
    q = s["quintiles"][h0]
    if len(q) == 5:
        spread = q.iloc[-1] - q.iloc[0]
        tail = "점수가 높을수록 수익이 좋았습니다" if spread > 0 else "점수가 높다고 수익이 더 좋지는 않았습니다"
        out.append(f"점수 상위 20% 그룹과 하위 20% 그룹의 수익률 차이는 {spread * 100:+.2f}%p입니다({tail}).")
    ic = s["ic"][h0]
    good = [COMP_LABELS[c] for c in COMPONENTS[1:] if ic[c]["t"] >= 2]
    bad = [COMP_LABELS[c] for c in COMPONENTS[1:] if ic[c]["t"] <= -2]
    if good:
        out.append(f"신호가 강할수록 수익이 좋았던 영역: {', '.join(good)}.")
    if bad:
        out.append(f"신호가 강할수록 오히려 수익이 나빴던 영역(단기 되돌림): {', '.join(bad)}.")
    if not good and not bad:
        out.append("어느 영역도 통계적으로 뚜렷한 예측력을 보이지 않았습니다(|t| < 2).")
    mismatch = [COMP_LABELS[c] for c in COMPONENTS[1:] if "확인 필요" in _weight_fit(c, ic[c]["t"])]
    if mismatch:
        out.append(f"현재 가중치 방향이 실제 신호 방향과 반대인 영역: {', '.join(mismatch)}. "
                   "config.py에서 부호를 바꾸거나 tune.py로 다시 맞춰 보세요.")
    if m["avg"] < 0 < m["avg_gross"]:
        out.append(f"비용을 빼기 전에는 플러스({_pct(m['avg_gross'])})였지만 비용 {p['cost'] * 100:.2f}%를 빼면 손실입니다. 매매 횟수를 줄이는 게 중요합니다.")
    return out


# ── 콘솔 ──────────────────────────────────────────────────────

def print_console(res: BacktestResult, s: dict) -> None:
    p = res.params
    bar = "═" * 78
    print(f"\n{bar}")
    print(f" 백테스트  |  신호일 {res.signal_dates[0]} ~ {res.signal_dates[-1]} ({p['days']}거래일)"
          f"  |  {ENTRY_LABELS[p['entry']]}  |  비용 {p['cost'] * 100:.2f}%")
    print(f" 매일 점수 상위 {p['top']}종목 매수 (후보 {p['pool']}종목 중, 대상 {p['universe']}종목)")
    print(bar)

    print("\n [보유기간별 성과] 거래당 평균, 비용 차감 후")
    print(f"  {'보유':<6}{'거래수':>6}{'전략 평균':>11}{'승률':>8}{'후보 평균':>11}{'초과수익':>10}{'코스피':>10}{'코스닥':>10}")
    for h, m in s["holds"].items():
        print(f"  {str(h) + '일':<6}{m['trades']:>7}{_pct(m['avg']):>12}{m['win_rate'] * 100:>8.1f}%"
              f"{_pct(m['pool_avg']):>12}{m['excess'] * 100:>+9.2f}%p{_pct(m['kospi_avg']):>11}{_pct(m['kosdaq_avg']):>11}")

    print("\n [점수 5분위별 평균 수익률] 5분위 = 점수 상위 20%")
    print("  보유   " + "".join(f"{q}분위".rjust(10) for q in range(1, 6)))
    for h, q in s["quintiles"].items():
        print(f"  {str(h) + '일':<6}" + "".join(_pct(v).rjust(11) for v in q.values))

    print("\n [영역별 예측력] IC = 날짜별 (점수 순위, 수익률 순위) 상관계수 평균. |t| >= 2면 우연이 아닐 가능성이 높음")
    print("  영역       " + "".join(f"{h}일 IC (t)".rjust(16) for h in p["holds"]) + "    판정     현재 가중치")
    h0 = p["holds"][0]
    for comp in COMPONENTS:
        cells = "".join(_ic_cell(s["ic"][h][comp]).rjust(17) for h in p["holds"])
        t0 = s["ic"][h0][comp]["t"]
        print(f"  {COMP_LABELS[comp]:<8}{cells}    {_verdict(t0):<8} {_weight_fit(comp, t0)}")

    eq = s["equity"].iloc[-1] - 1
    print(f"\n [누적 수익] {s['equity_hold']}일 보유, 겹치지 않게 교체 · 전략 최대 낙폭 {s['mdd'] * 100:.1f}%")
    print("  " + "   ".join(f"{k} {_pct(v, 1)}" for k, v in eq.items()))

    print("\n [해석]")
    for line in insights(res, s):
        print(f"  - {line}")
    print(f"\n{bar}")
    for c in CAVEATS:
        print(f" ※ {c}")
    print(bar)


def save_csv(res: BacktestResult, path: Path) -> None:
    cols = ["date", "rank", "picked", "code", "name", "market", "total", "volume", "flow", "disclosure", "technical",
            "penalty", "change", "vol_ratio", "rsi", "fillable", "entry"] + [f"ret_{h}" for h in res.params["holds"]] + ["reasons"]
    df = res.rows[cols].sort_values(["date", "rank"])
    df.to_csv(path, index=False, encoding="utf-8-sig")


# ── HTML ──────────────────────────────────────────────────────

_CSS = """
:root { color-scheme: light;
  --page:#f9f9f7; --surface:#fcfcfb; --ink:#0b0b0b; --ink2:#52514e; --muted:#898781;
  --grid:#e1e0d9; --axis:#c3c2b7; --border:rgba(11,11,11,0.10);
  --s1:#2a78d6; --s2:#eb6834; --s3:#1baf7a; --s4:#eda100;
  --up:#c62f2f; --down:#1c5cab; --note-bg:#f3f1ea; }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) { color-scheme: dark;
    --page:#0d0d0d; --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --muted:#898781;
    --grid:#2c2c2a; --axis:#383835; --border:rgba(255,255,255,0.10);
    --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500;
    --up:#ef7a7a; --down:#6da7ec; --note-bg:#22221f; }
}
:root[data-theme="dark"] { color-scheme: dark;
  --page:#0d0d0d; --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --muted:#898781;
  --grid:#2c2c2a; --axis:#383835; --border:rgba(255,255,255,0.10);
  --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500;
  --up:#ef7a7a; --down:#6da7ec; --note-bg:#22221f; }
* { box-sizing:border-box; }
body { margin:0; background:var(--page); color:var(--ink);
  font:15px/1.55 system-ui,-apple-system,"Segoe UI","Malgun Gothic","Apple SD Gothic Neo",sans-serif; }
.wrap { max-width:960px; margin:0 auto; padding:28px 16px 56px; }
h1 { font-size:24px; margin:0 0 4px; }
h2 { font-size:17px; margin:0 0 4px; }
.sub, .cap { color:var(--ink2); font-size:13px; }
.cap { margin:0 0 12px; }
.card { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:18px 20px; margin:16px 0; }
.tiles { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:18px 0 4px; }
.tile { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:14px 16px; }
.tile .label { color:var(--ink2); font-size:13px; }
.tile .value { font-size:26px; font-weight:600; margin-top:2px; }
.tile .note { color:var(--muted); font-size:12px; }
.up { color:var(--up); } .down { color:var(--down); }
ul.insights { margin:8px 0 0; padding-left:20px; } ul.insights li { margin:4px 0; }
.legend { display:flex; flex-wrap:wrap; gap:16px; font-size:13px; color:var(--ink2); margin:0 0 6px; }
.legend span { display:inline-flex; align-items:center; gap:6px; }
.key-line { width:16px; height:2px; border-radius:1px; display:inline-block; }
.key-rect { width:10px; height:10px; border-radius:2px; display:inline-block; }
.chart { position:relative; }
.chart svg { width:100%; height:auto; display:block; overflow:visible; }
.chart svg:focus { outline:2px solid var(--axis); outline-offset:4px; border-radius:4px; }
.tick { fill:var(--muted); font-size:11px; font-variant-numeric:tabular-nums; }
.endlabel { fill:var(--ink2); font-size:12px; }
.bar { cursor:default; } .bar:hover, .bar:focus { opacity:.8; outline:none; }
.tip { position:absolute; top:8px; display:none; pointer-events:none; background:var(--surface); color:var(--ink);
  border:1px solid var(--border); border-radius:8px; padding:8px 10px; font-size:12px; min-width:150px;
  box-shadow:0 4px 14px rgba(0,0,0,.12); z-index:2; }
.tip-head { color:var(--ink2); margin-bottom:4px; }
.tip-row { display:flex; align-items:center; gap:8px; white-space:nowrap; }
.tip-row strong { font-variant-numeric:tabular-nums; min-width:58px; }
.tip-row span:last-child { color:var(--ink2); }
.tbl { overflow-x:auto; }
table { width:100%; border-collapse:collapse; font-size:13px; }
th, td { padding:7px 8px; border-bottom:1px solid var(--grid); text-align:right; white-space:nowrap;
  font-variant-numeric:tabular-nums; }
th { color:var(--ink2); font-weight:600; font-size:12px; }
td.l, th.l { text-align:left; } tr:last-child td { border-bottom:none; }
details { margin-top:10px; } summary { cursor:pointer; color:var(--ink2); font-size:13px; }
.notes { background:var(--note-bg); border-radius:10px; padding:12px 16px; font-size:13px; color:var(--ink2); }
.notes p { margin:4px 0; }
@media (max-width:640px) { .tiles { grid-template-columns:repeat(2,1fr); } }
"""

_JS = """
(function () {
  function makeRow(color, value, name, rect) {
    var row = document.createElement('div'); row.className = 'tip-row';
    var key = document.createElement('span'); key.className = rect ? 'key-rect' : 'key-line';
    key.style.background = color; row.appendChild(key);
    var v = document.createElement('strong'); v.textContent = value; row.appendChild(v);
    var n = document.createElement('span'); n.textContent = name; row.appendChild(n);
    return row;
  }
  function place(wrap, tip, xPx) {
    var w = wrap.clientWidth;
    var left = xPx + 14;
    if (left + tip.offsetWidth > w) left = xPx - 14 - tip.offsetWidth;
    tip.style.left = Math.max(0, left) + 'px';
  }
  function fmt(v) { return (v >= 0 ? '+' : '') + v.toFixed(2) + '%'; }

  document.querySelectorAll('[data-line-chart]').forEach(function (wrap) {
    var data = JSON.parse(wrap.querySelector('script[type="application/json"]').textContent);
    var svg = wrap.querySelector('svg'), hair = svg.querySelector('.hair'), tip = wrap.querySelector('.tip');
    var current = data.labels.length - 1;
    function show(i) {
      current = i;
      var x = data.x0 + i * data.dx;
      hair.setAttribute('x1', x); hair.setAttribute('x2', x); hair.style.display = '';
      tip.replaceChildren();
      var head = document.createElement('div'); head.className = 'tip-head'; head.textContent = data.labels[i];
      tip.appendChild(head);
      data.series.forEach(function (s) { tip.appendChild(makeRow(s.color, fmt(s.values[i]), s.name)); });
      tip.style.display = 'block';
      place(wrap, tip, x * svg.getBoundingClientRect().width / data.width);
    }
    function hide() { hair.style.display = 'none'; tip.style.display = 'none'; }
    svg.querySelector('.overlay').addEventListener('pointermove', function (e) {
      var r = svg.getBoundingClientRect();
      var x = (e.clientX - r.left) * data.width / r.width;
      show(Math.max(0, Math.min(data.labels.length - 1, Math.round((x - data.x0) / data.dx))));
    });
    svg.addEventListener('pointerleave', hide);
    svg.addEventListener('focus', function () { show(current); });
    svg.addEventListener('blur', hide);
    svg.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowLeft') { show(Math.max(0, current - 1)); e.preventDefault(); }
      if (e.key === 'ArrowRight') { show(Math.min(data.labels.length - 1, current + 1)); e.preventDefault(); }
    });
  });

  document.querySelectorAll('[data-bar-chart]').forEach(function (wrap) {
    var svg = wrap.querySelector('svg'), tip = wrap.querySelector('.tip');
    var width = parseFloat(svg.getAttribute('viewBox').split(' ')[2]);
    function show(bar) {
      tip.replaceChildren();
      var head = document.createElement('div'); head.className = 'tip-head'; head.textContent = bar.dataset.group;
      tip.appendChild(head);
      tip.appendChild(makeRow(bar.getAttribute('fill'), bar.dataset.value, bar.dataset.series, true));
      tip.style.display = 'block';
      var cx = parseFloat(bar.dataset.cx);
      place(wrap, tip, cx * svg.getBoundingClientRect().width / width);
    }
    function hide() { tip.style.display = 'none'; }
    svg.querySelectorAll('.bar').forEach(function (bar) {
      bar.addEventListener('pointerenter', function () { show(bar); });
      bar.addEventListener('focus', function () { show(bar); });
      bar.addEventListener('pointerleave', hide);
      bar.addEventListener('blur', hide);
    });
  });
})();
"""


def _ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    """lo~hi를 덮는 깔끔한 눈금."""
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if (hi - lo) / (m * mag) <= n)
    start, end = math.floor(lo / step) * step, math.ceil(hi / step) * step
    count = int(round((end - start) / step))
    return [round(start + i * step, 10) for i in range(count + 1)]


def _tick_label(v: float) -> str:
    return f"{v:+g}%" if v else "0%"


def _json_script(data) -> str:
    return '<script type="application/json">' + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c") + "</script>"


def _line_chart(equity: pd.DataFrame) -> str:
    """누적 수익률 꺾은선 (시작점 0% 포함)."""
    W, H, L, R, T, B = 880, 320, 52, 128, 14, 30
    vals = (equity - 1) * 100
    labels = ["시작"] + [f"{d:%Y-%m-%d}" for d in vals.index]
    series = {name: [0.0] + [float(v) for v in vals[name]] for name in vals.columns}
    allv = [v for s in series.values() for v in s]
    ticks = _ticks(min(allv), max(allv))
    lo, hi = ticks[0], ticks[-1]
    n = len(labels)
    dx = (W - L - R) / (n - 1)

    def y(v: float) -> float:
        return T + (hi - v) / (hi - lo) * (H - T - B)

    parts = [f'<svg viewBox="0 0 {W} {H}" tabindex="0" role="img" aria-label="누적 수익률 추이. 좌우 화살표로 날짜 이동">']
    for t in ticks:
        stroke = "var(--axis)" if t == 0 else "var(--grid)"
        parts.append(f'<line x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="{stroke}" stroke-width="1"/>')
        parts.append(f'<text class="tick" x="{L - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{_tick_label(t)}</text>')
    step = max(1, (n - 1) // 6)
    for i in range(1, n, step):
        parts.append(f'<text class="tick" x="{L + i * dx:.1f}" y="{H - 8}" text-anchor="middle">{labels[i][5:].replace("-", "/")}</text>')
    parts.append(f'<line class="hair" x1="0" x2="0" y1="{T}" y2="{H - B}" stroke="var(--axis)" stroke-width="1" style="display:none"/>')

    placed = []   # 끝 라벨이 겹치면 생략하고 범례·툴팁에 맡긴다
    for k, (name, values) in enumerate(series.items()):
        color = SERIES_VARS[k]
        pts = " ".join(f"{L + i * dx:.1f},{y(v):.1f}" for i, v in enumerate(values))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')
        ex, ey = L + (n - 1) * dx, y(values[-1])
        parts.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4" fill="{color}" stroke="var(--surface)" stroke-width="2"/>')
        if all(abs(ey - p) >= 14 for p in placed):
            placed.append(ey)
            parts.append(f'<text class="endlabel" x="{ex + 10:.1f}" y="{ey + 4:.1f}">{html.escape(name)} {values[-1]:+.1f}%</text>')
    parts.append(f'<rect class="overlay" x="{L}" y="{T}" width="{W - L - R}" height="{H - T - B}" fill="transparent"/>')
    parts.append("</svg>")

    legend = "".join(f'<span><i class="key-line" style="background:{SERIES_VARS[k]}"></i>{html.escape(name)}</span>'
                     for k, name in enumerate(series))
    data = {"width": W, "x0": L, "dx": dx, "labels": labels,
            "series": [{"name": name, "values": v, "color": SERIES_VARS[k]} for k, (name, v) in enumerate(series.items())]}
    return (f'<div class="legend">{legend}</div><div class="chart" data-line-chart>{"".join(parts)}'
            f'<div class="tip"></div>{_json_script(data)}</div>')


def _bar_path(x: float, w: float, y0: float, yv: float) -> str:
    """기준선 쪽은 각지고 값 쪽 끝만 4px 둥근 막대."""
    r = min(4.0, abs(y0 - yv), w / 2)
    if yv <= y0:      # 양수: 위로
        return (f"M{x:.1f},{y0:.1f} V{yv + r:.1f} Q{x:.1f},{yv:.1f} {x + r:.1f},{yv:.1f} "
                f"H{x + w - r:.1f} Q{x + w:.1f},{yv:.1f} {x + w:.1f},{yv + r:.1f} V{y0:.1f} Z")
    return (f"M{x:.1f},{y0:.1f} V{yv - r:.1f} Q{x:.1f},{yv:.1f} {x + r:.1f},{yv:.1f} "
            f"H{x + w - r:.1f} Q{x + w:.1f},{yv:.1f} {x + w:.1f},{yv - r:.1f} V{y0:.1f} Z")


def _bar_chart(quintiles: dict) -> str:
    """점수 5분위(가로) × 보유기간(색) 평균 수익률 묶은 막대."""
    W, H, L, R, T, B = 880, 280, 52, 16, 14, 46
    holds = list(quintiles)
    groups = [f"{q}분위" for q in range(1, 6)]
    vals = {h: [float(v) * 100 for v in quintiles[h].values] for h in holds}
    ticks = _ticks(min(0, *[v for s in vals.values() for v in s]), max(0, *[v for s in vals.values() for v in s]))
    lo, hi = ticks[0], ticks[-1]

    def y(v: float) -> float:
        return T + (hi - v) / (hi - lo) * (H - T - B)

    gw = (W - L - R) / 5
    bw = min(24.0, (gw * 0.6 - 2 * (len(holds) - 1)) / len(holds))
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="점수 5분위별 평균 수익률">']
    for t in ticks:
        stroke = "var(--axis)" if t == 0 else "var(--grid)"
        parts.append(f'<line x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="{stroke}" stroke-width="1"/>')
        parts.append(f'<text class="tick" x="{L - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{_tick_label(t)}</text>')
    for g, name in enumerate(groups):
        gx = L + g * gw
        sub = "점수 하위 20%" if g == 0 else "점수 상위 20%" if g == 4 else ""
        parts.append(f'<text class="tick" x="{gx + gw / 2:.1f}" y="{H - 24}" text-anchor="middle">{name}</text>')
        if sub:
            parts.append(f'<text class="tick" x="{gx + gw / 2:.1f}" y="{H - 8}" text-anchor="middle">{sub}</text>')
        total_w = len(holds) * bw + 2 * (len(holds) - 1)
        for k, h in enumerate(holds):
            v = vals[h][g]
            x = gx + (gw - total_w) / 2 + k * (bw + 2)
            parts.append(f'<path class="bar" tabindex="0" d="{_bar_path(x, bw, y(0), y(v))}" fill="{SERIES_VARS[k]}" '
                         f'data-group="{name}" data-series="{h}일 보유" data-value="{v:+.2f}%" data-cx="{x + bw / 2:.1f}"/>')
    parts.append("</svg>")
    legend = "".join(f'<span><i class="key-rect" style="background:{SERIES_VARS[k]}"></i>{h}일 보유</span>'
                     for k, h in enumerate(holds))
    return f'<div class="legend">{legend}</div><div class="chart" data-bar-chart>{"".join(parts)}<div class="tip"></div></div>'


def _cls(v: float) -> str:
    return "up" if v > 0 else "down" if v < 0 else ""


def _pct_td(v: float, digits: int = 2) -> str:
    return f'<td class="{_cls(v) if not math.isnan(v) else ""}">{_pct(v, digits)}</td>'


def save_html(res: BacktestResult, s: dict, path: Path) -> None:
    e = html.escape
    p = res.params
    h0 = p["holds"][0]
    m = s["holds"][h0]
    eq_last = s["equity"].iloc[-1] - 1
    strat_total = eq_last.iloc[0]

    tiles = f"""
<div class="tiles">
  <div class="tile"><div class="label">거래당 평균 수익률</div><div class="value {_cls(m['avg'])}">{_pct(m['avg'])}</div><div class="note">{h0}일 보유 · 비용 차감 후</div></div>
  <div class="tile"><div class="label">승률</div><div class="value">{m['win_rate'] * 100:.1f}%</div><div class="note">{m['trades']}회 거래</div></div>
  <div class="tile"><div class="label">후보 평균 대비</div><div class="value {_cls(m['excess'])}">{m['excess'] * 100:+.2f}%p</div><div class="note">0보다 크면 점수가 효과 있음</div></div>
  <div class="tile"><div class="label">누적 수익률</div><div class="value {_cls(strat_total)}">{_pct(strat_total, 1)}</div><div class="note">최대 낙폭 {s['mdd'] * 100:.1f}%</div></div>
</div>"""

    hold_rows = "".join(
        f"<tr><td class='l'>{h}일</td><td>{v['trades']}</td>{_pct_td(v['avg'])}<td>{v['win_rate'] * 100:.1f}%</td>"
        f"{_pct_td(v['pool_avg'])}<td class='{_cls(v['excess'])}'>{v['excess'] * 100:+.2f}%p</td>"
        f"<td>{v['beat_pool_days'] * 100:.0f}%</td>{_pct_td(v['kospi_avg'])}{_pct_td(v['kosdaq_avg'])}</tr>"
        for h, v in s["holds"].items())
    q_rows = "".join(f"<tr><td class='l'>{h}일</td>" + "".join(_pct_td(float(v)) for v in q.values) + "</tr>"
                     for h, q in s["quintiles"].items())
    ic_rows = "".join(
        f"<tr><td class='l'>{COMP_LABELS[c]}</td>"
        + "".join(f"<td>{_ic_cell(s['ic'][h][c])}</td>" for h in p["holds"])
        + f"<td>{_verdict(s['ic'][h0][c]['t'])}</td><td class='l'>{_weight_fit(c, s['ic'][h0][c]['t'])}</td></tr>"
        for c in COMPONENTS)
    eq = s["equity"] - 1
    eq_rows = "".join(f"<tr><td class='l'>{d:%Y-%m-%d}</td>" + "".join(_pct_td(float(v), 1) for v in row) + "</tr>"
                      for d, row in eq.iterrows())

    recent_dates = res.signal_dates[-10:]
    picks = res.rows[res.rows["picked"] & res.rows["date"].isin(recent_dates)].sort_values(["date", "rank"], ascending=[False, True])
    pick_rows = "".join(
        f"<tr><td class='l'>{r.date:%m/%d}</td><td>{int(r.rank)}</td><td class='l'>{e(r.name)}</td><td>{r.total:.1f}</td>"
        + "".join(_pct_td(getattr(r, f'ret_{h}')) for h in p["holds"])
        + f"<td class='l sub'>{e(r.reasons)}</td></tr>"
        for r in picks.itertuples())

    holds_th = "".join(f"<th>{h}일 IC (t)</th>" for h in p["holds"])
    ret_th = "".join(f"<th>{h}일 수익</th>" for h in p["holds"])
    eq_th = "".join(f"<th>{e(c)}</th>" for c in s["equity"].columns)
    insight_items = "".join(f"<li>{e(x)}</li>" for x in insights(res, s))
    caveats = "".join(f"<p>※ {e(c)}</p>" for c in CAVEATS)

    doc = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>추천 로직 백테스트</title>
<style>{_CSS}</style></head>
<body><div class="wrap">
<h1>추천 로직 백테스트</h1>
<div class="sub">신호일 {res.signal_dates[0]} ~ {res.signal_dates[-1]} ({p['days']}거래일) · {ENTRY_LABELS[p['entry']]} ·
매일 점수 상위 {p['top']}종목 (후보 {p['pool']}종목 중) · 왕복 비용 {p['cost'] * 100:.2f}%</div>
{tiles}

<div class="card"><h2>해석</h2><ul class="insights">{insight_items}</ul></div>

<div class="card">
<h2>누적 수익률</h2>
<p class="cap">{s['equity_hold']}일 보유 후 교체를 반복했을 때. 후보 전체 평균은 같은 날 후보를 모두 샀을 때로, 점수 없이 고른 경우의 기준선입니다.</p>
{_line_chart(s['equity'])}
<details><summary>표로 보기</summary><div class="tbl"><table><tr><th class="l">날짜</th>{eq_th}</tr>{eq_rows}</table></div></details>
</div>

<div class="card">
<h2>점수 구간별 평균 수익률</h2>
<p class="cap">날짜마다 후보를 점수 순으로 5개 그룹으로 나눴습니다. 오른쪽(상위)으로 갈수록 막대가 높아야 점수가 제 역할을 하는 것입니다.</p>
{_bar_chart(s['quintiles'])}
<details><summary>표로 보기</summary><div class="tbl"><table><tr><th class="l">보유</th><th>1분위(하위)</th><th>2분위</th><th>3분위</th><th>4분위</th><th>5분위(상위)</th></tr>{q_rows}</table></div></details>
</div>

<div class="card">
<h2>보유기간별 성과</h2>
<p class="cap">거래당 평균, 비용 차감 후. 지수는 같은 시점에 사고판 경우(비용 없음).</p>
<div class="tbl"><table>
<tr><th class="l">보유</th><th>거래수</th><th>전략 평균</th><th>승률</th><th>후보 평균</th><th>초과수익</th><th>후보 평균을 이긴 날</th><th>코스피</th><th>코스닥</th></tr>
{hold_rows}</table></div>
</div>

<div class="card">
<h2>영역별 예측력 (IC)</h2>
<p class="cap">날짜마다 각 영역 신호(가중치와 무관한 원래 신호)의 순위와 실제 수익률 순위의 상관계수를 구해 평균했습니다. 양수면 신호가 강할수록 수익이 좋았고, 음수면 오히려 나빴다는 뜻입니다. |IC| 0.03 이상이면 의미 있는 편이고, 괄호 안 t값이 ±2를 넘으면 우연이 아닐 가능성이 높습니다. 판정은 {h0}일 보유 기준이며, 현재 가중치의 부호가 신호 방향과 같으면 '방향 맞음'입니다.</p>
<div class="tbl"><table><tr><th class="l">영역</th>{holds_th}<th>판정</th><th class="l">현재 가중치</th></tr>{ic_rows}</table></div>
</div>

<div class="card">
<h2>최근 선정 종목</h2>
<p class="cap">최근 10거래일 동안 매일 고른 종목과 실제 수익률(비용 차감 후). 전체 내역은 CSV에 있습니다.</p>
<div class="tbl"><table><tr><th class="l">신호일</th><th>순위</th><th class="l">종목</th><th>점수</th>{ret_th}<th class="l">근거</th></tr>{pick_rows}</table></div>
</div>

<div class="notes">{caveats}</div>
</div>
<script>{_JS}</script>
</body></html>"""
    path.write_text(doc, encoding="utf-8")
