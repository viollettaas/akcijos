"""Plotly grafikai."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

UP, DOWN = "#22d39a", "#ff5c7a"
BLUE, AMBER, PURPLE = "#5b8cff", "#c98500", "#b06cf5"
BG, GRID, MUTED, TEXT = "#0a0e17", "#1c2536", "#8b9ab0", "#e6edf6"


def heatmap(signals: pd.DataFrame) -> go.Figure:
    s = signals
    sectors = s.groupby("sector", sort=False).dollar_vol.sum()
    # Pirmas langelis yra visa rinka. Jis ir sektorių juostos neutralios: jų spalva nieko nereiškia.
    head = 1 + len(sectors)
    ids = ["rinka"] + [f"s:{x}" for x in sectors.index] + list(s.ticker)
    labels = [""] + list(sectors.index) + list(s.ticker)
    parents = [""] + ["rinka"] * len(sectors) + [f"s:{x}" for x in s.sector]
    values = [sectors.sum()] + list(sectors) + list(s.dollar_vol)
    text = [""] * head + [f"{v:+.1f} %" for v in s.chg1]
    hover = ["Visos rodomos akcijos"] + [f"<b>{n}</b>" for n in sectors.index] + [
        f"<b>{r.ticker}</b> {r.name_}<br>{r.close:,.2f} $ ({r.chg1:+.2f} %)<br>Apyvarta {r.dollar_vol / 1e9:.1f} mlrd. $<br>Balas {r.score:.2f}"
        for r in s.rename(columns={"name": "name_"}).itertuples()]
    fig = go.Figure(go.Treemap(
        ids=ids, labels=labels, parents=parents, values=values, branchvalues="total", text=text,
        texttemplate="<b>%{label}</b><br>%{text}", hovertext=hover, hovertemplate="%{hovertext}<extra></extra>",
        marker=dict(colors=[0] * head + list(s.chg1), cmin=-4, cmid=0, cmax=4, line=dict(color=BG, width=2),
                    colorscale=[[0, "#e0405f"], [0.5, "#232d40"], [1, "#0a8f63"]],
                    colorbar=dict(title="Pokytis, %", thickness=10, tickfont=dict(color=MUTED))),
        textfont=dict(color="#ffffff"), pathbar=dict(visible=False), tiling=dict(pad=2)))
    fig.update_layout(height=560, margin=dict(l=0, r=0, t=8, b=0), paper_bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT))
    return fig


def growth(lines: pd.DataFrame, names: dict[str, tuple[str, str]]) -> go.Figure:
    """names: stulpelis -> (pavadinimas, spalva)."""
    fig = go.Figure()
    for column, (name, color) in names.items():
        fig.add_trace(go.Scatter(x=lines.date, y=lines[column], name=name, mode="lines", line=dict(color=color, width=2),
                                 hovertemplate="%{y:,.0f} $"))
    fig.update_xaxes(type="date", showgrid=False, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED), ticksuffix=" $")
    fig.update_layout(height=340, margin=dict(l=0, r=8, t=8, b=0), hovermode="x unified", paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT), hoverlabel=dict(bgcolor="#121a29", bordercolor="#2b3750"),
                      legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0))
    return fig


def candles(bars: pd.DataFrame, ticker: str, days: int, show: set[str], trades: list[dict] | None = None) -> go.Figure:
    """bars – su indikatoriais; show – kurie sluoksniai įjungti: sma20, sma50, bb, vol, rsi, macd."""
    df = bars.tail(days)
    panels = [("price", 5.0)] + [(k, h) for k, h in (("vol", 1.0), ("rsi", 1.3), ("macd", 1.5)) if k in show]
    row = {name: i + 1 for i, (name, _) in enumerate(panels)}
    fig = make_subplots(rows=len(panels), cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[h for _, h in panels])
    line = lambda col, name, color, r, **kw: fig.add_trace(
        go.Scatter(x=df.date, y=df[col], name=name, mode="lines", line=dict(color=color, width=2),
                   hovertemplate="%{y:,.2f}", **kw), row=r, col=1)
    if "bb" in show:
        soft = dict(color="rgba(176,108,245,.55)", width=1)
        fig.add_trace(go.Scatter(x=df.date, y=df.bb_up, name="Bollinger viršus", line=soft, hovertemplate="%{y:,.2f}"), row=1, col=1)
        fig.add_trace(go.Scatter(x=df.date, y=df.bb_low, name="Bollinger apačia", line=soft, fill="tonexty",
                                 fillcolor="rgba(176,108,245,.10)", hovertemplate="%{y:,.2f}"), row=1, col=1)
    fig.add_trace(go.Candlestick(x=df.date, open=df.open, high=df.high, low=df.low, close=df.close, name=ticker, showlegend=False,
                                 increasing=dict(line=dict(color=UP, width=1), fillcolor=UP),
                                 decreasing=dict(line=dict(color=DOWN, width=1), fillcolor=DOWN)), row=1, col=1)
    if "sma20" in show:
        line("sma20", "20 d. vidurkis", BLUE, 1)
    if "sma50" in show:
        line("sma50", "50 d. vidurkis", AMBER, 1)
    for buy, name in ((True, "Pirkimas"), (False, "Pardavimas")):
        pts = _trade_points(df, [t for t in trades or [] if t["buy"] == buy], buy)
        if pts:
            fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], text=[p[2] for p in pts], mode="markers", name=name,
                                     marker=dict(symbol="triangle-up" if buy else "triangle-down", size=11, color=UP if buy else DOWN,
                                                 line=dict(color=BG, width=2)), hovertemplate="%{text}"), row=1, col=1)
    if "vol" in show:
        fig.add_trace(go.Bar(x=df.date, y=df.volume, name="Apyvarta", showlegend=False, opacity=0.6,
                             marker_color=[UP if c >= o else DOWN for o, c in zip(df.open, df.close)],
                             hovertemplate="%{y:.3s}"), row=row["vol"], col=1)
        fig.update_yaxes(title_text="Apyvarta", nticks=3, row=row["vol"], col=1)
    if "rsi" in show:
        line("rsi", "RSI 14", PURPLE, row["rsi"], showlegend=False)
        for level in (30, 70):
            fig.add_hline(y=level, line=dict(color="#3b4a66", width=1), row=row["rsi"], col=1)
        fig.update_yaxes(title_text="RSI", range=[0, 100], tickvals=[30, 70], row=row["rsi"], col=1)
    if "macd" in show:
        fig.add_trace(go.Bar(x=df.date, y=df.macd_hist, name="MACD skirtumas", showlegend=False, opacity=0.5,
                             marker_color=[UP if v >= 0 else DOWN for v in df.macd_hist.fillna(0)], hovertemplate="%{y:,.2f}"), row=row["macd"], col=1)
        line("macd", "MACD", BLUE, row["macd"])
        line("macd_signal", "MACD signalas", AMBER, row["macd"])
        fig.update_yaxes(title_text="MACD", nticks=3, row=row["macd"], col=1)
    fig.update_xaxes(type="category", nticks=8, gridcolor=GRID, showgrid=False, rangeslider_visible=False, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED), title_font=dict(color=MUTED, size=11))
    fig.update_layout(height=int(90 + 72 * sum(h for _, h in panels)), margin=dict(l=0, r=8, t=8, b=0), hovermode="x unified",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(color=TEXT), bargap=0.25,
                      hoverlabel=dict(bgcolor="#121a29", bordercolor="#2b3750"), legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0))
    return fig


def _trade_points(df: pd.DataFrame, trades: list[dict], buy: bool) -> list[tuple]:
    """Tos pačios dienos sandorius sujungia į vieną žymę; savaitgalio sandoris rodomas kitą prekybos dieną."""
    by_day: dict[str, list[str]] = {}
    for t in trades:
        later = df[df.date >= t["date"]]
        if later.empty or t["date"] < df.date.iloc[0]:
            continue
        by_day.setdefault(later.date.iloc[0], []).append(t["text"])
    gap = (df.high.max() - df.low.min()) * 0.03
    bars = df.set_index("date")
    return [(d, bars.at[d, "low"] - gap if buy else bars.at[d, "high"] + gap,
             "<br>".join(x[:5] + ([f"ir dar {len(x) - 5}"] if len(x) > 5 else []))) for d, x in by_day.items()]
