"""Žvakių modeliai, balas ir indikatoriai. Formulės tos pačios kaip ankstesniame dashboarde."""
from __future__ import annotations

import pandas as pd

NO_PATTERN = "Nėra aiškaus modelio"


def candle_pattern(bars: pd.DataFrame) -> tuple[str, int]:
    """Paskutinių 1–3 dienų žvakių modelis ir jo kryptis (1 kyla, -1 krinta, 0 neaišku)."""
    a, b, c = (bars.iloc[i] for i in (-3, -2, -1))
    body = lambda x: abs(x.close - x.open)
    bull, bear = (lambda x: x.close > x.open), (lambda x: x.close < x.open)
    down = c.close < bars.iloc[-6].close
    lower, upper = min(c.open, c.close) - c.low, c.high - max(c.open, c.close)
    middle = (a.open + a.close) / 2
    if bear(a) and body(b) < 0.3 * body(a) and bull(c) and c.close > middle:
        return "Ryto žvaigždė", 1
    if bull(a) and body(b) < 0.3 * body(a) and bear(c) and c.close < middle:
        return "Vakaro žvaigždė", -1
    if bull(a) and bull(b) and bull(c) and a.close < b.close < c.close:
        return "Trys balti kareiviai", 1
    if bear(a) and bear(b) and bear(c) and a.close > b.close > c.close:
        return "Trys juodos varnos", -1
    if bear(b) and bull(c) and c.close >= b.open and c.open <= b.close:
        return "Bulių apžioja", 1
    if bull(b) and bear(c) and c.open >= b.close and c.close <= b.open:
        return "Meškų apžioja", -1
    if lower > 2 * body(c) and upper < body(c) and down:
        return "Plaktukas", 1
    if upper > 2 * body(c) and lower < body(c) and not down:
        return "Krentanti žvaigždė", -1
    if body(c) < 0.1 * max(c.high - c.low, 1e-9):
        return "Doji (neapsisprendimas)", 0
    return NO_PATTERN, 0


def compute_signals(prices: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """Kiekvienos akcijos signalai ir balas, surikiuoti nuo geriausio."""
    info = universe.set_index("ticker")
    rows = []
    for ticker, bars in prices.sort_values("date").groupby("ticker", sort=False):
        if len(bars) < 55 or ticker not in info.index:
            continue
        close, last = bars.close, bars.iloc[-1]
        sma20, sma50 = close.tail(20).mean(), close.tail(50).mean()
        m = bars.tail(20)
        spread = (m.high - m.low).clip(lower=1e-9)
        cmf = (((m.close - m.low) - (m.high - m.close)) / spread * m.volume).sum() / max(m.volume.sum(), 1)
        t10 = bars.tail(10)
        up_share = t10.volume[t10.close >= t10.open].sum() / max(t10.volume.sum(), 1) * 100
        relvol = last.volume / max(bars.volume.iloc[-21:-1].mean(), 1)
        change = lambda past: (last.close / past - 1) * 100
        chg1 = change(close.iloc[-2])
        pattern, bias = candle_pattern(bars)
        volume_signal = (1 if chg1 > 0 else -1) if relvol > 1.5 else 0
        score = 2 * bias + 10 * cmf + (1 if last.close > sma20 else -1) + (1 if last.close > sma50 else -1) + volume_signal
        rows.append({"ticker": ticker, "name": info.at[ticker, "name"], "sector": info.at[ticker, "sector"],
                     "score": round(score, 2), "pattern": pattern, "bias": bias, "chg1": chg1, "chg5": change(close.iloc[-6]),
                     "chg_period": change(close.iloc[0]), "period_days": len(bars), "relvol": relvol, "cmf20": cmf,
                     "up_share": up_share, "above20": last.close > sma20, "above50": last.close > sma50,
                     "close": last.close, "dollar_vol": last.close * last.volume, "date": last.date})
    out = pd.DataFrame(rows).sort_values("score", ascending=False, kind="stable").reset_index(drop=True)
    out.insert(0, "rank", out.index + 1)
    return out


def add_indicators(bars: pd.DataFrame) -> pd.DataFrame:
    df = bars.sort_values("date").reset_index(drop=True).copy()
    c = df.close
    df["sma20"], df["sma50"] = c.rolling(20).mean(), c.rolling(50).mean()
    sd = c.rolling(20).std(ddof=0)
    df["bb_up"], df["bb_low"] = df.sma20 + 2 * sd, df.sma20 - 2 * sd
    diff = c.diff()
    # Wilder RSI: pirma reikšmė yra 14 dienų vidurkis, toliau glodinama.
    def wilder(s: pd.Series) -> pd.Series:
        seeded = s.copy()
        seeded.iloc[:14] = float("nan")
        seeded.iloc[14] = s.iloc[1:15].mean()
        return seeded.ewm(alpha=1 / 14, adjust=False).mean()
    if len(df) > 14:
        gain, loss = wilder(diff.clip(lower=0)), wilder(-diff.clip(upper=0))
        df["rsi"] = 100 - 100 / (1 + gain / loss.clip(lower=1e-9))
    else:
        df["rsi"] = float("nan")
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    signal = macd.ewm(span=9, adjust=False).mean()
    ready = df.index >= 33
    df["macd"], df["macd_signal"] = macd.where(ready), signal.where(ready)
    df["macd_hist"] = df.macd - df.macd_signal
    return df
