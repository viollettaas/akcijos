"""Balų patikrinimas istorijoje. Rezultatus įrašo į patikra.csv ir patikra_kreives.csv. Paleidimas: python patikra.py

Sprendimas priimamas dienos pabaigoje, perkama kitos dienos atidarymo kaina, 0,1 % išlaidų perkant ir tiek pat parduodant,
dividendai įskaityti. Įmonių finansai čia netikrinami: nemokamo šaltinio su tuo metu žinomais skaičiais nėra.
"""
from __future__ import annotations

import datetime as dt
import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import data

START = "2018-01-02"
COST = 0.001
# Didžiausios JAV įmonės 2017 m. pabaigoje (apytikslis S&P 100). Kelių vėliau nupirktų ar iš biržos išėjusių įmonių kainų nebėra.
LIST_2017 = """AAPL ABBV ABT ACN AIG ALL AMGN AMZN AXP BA BAC BIIB BKNG BLK BMY BRK-B C CAT CHTR CL CMCSA COF COP COST CSCO CVS CVX
DHR DIS DUK DD EMR EXC F META FDX FOXA GD GE GILD GM GOOGL GS HAL HD HON IBM INTC JNJ JPM KHC KMI KO LLY LMT LOW MA MCD MDLZ MDT
MET MMM MO MRK MS MSFT NEE NKE ORCL OXY PEP PFE PG PM PYPL QCOM RTX SBUX SLB SO SPG T TGT TXN UNH UNP UPS USB V VZ WFC WMT XOM""".split()


def fetch(ticker: str) -> pd.DataFrame:
    r = requests.get(f"{data.YAHOO}/v8/finance/chart/{ticker}", params={"range": "10y", "interval": "1d"}, headers=data.HEADERS, timeout=30)
    r.raise_for_status()
    rows = data.parse_chart(ticker, r.json()["chart"]["result"][0], dt.datetime.now(dt.timezone.utc), days=5000)
    return pd.DataFrame(rows, columns=data.PRICE_COLUMNS)


def old_score(o, h, l, c, v) -> pd.DataFrame:
    """Ankstesnis balas (signals.compute_signals) visoms dienoms iš karto."""
    body = lambda s: (c - o).abs().shift(s)
    bull, bear = (lambda s: (c > o).shift(s, fill_value=False)), (lambda s: (c < o).shift(s, fill_value=False))
    lower, upper = np.minimum(o, c) - l, h - np.maximum(o, c)
    middle, down, small = (o.shift(2) + c.shift(2)) / 2, c < c.shift(5), body(1) < 0.3 * body(2)
    rules = [(bear(2) & small & bull(0) & (c > middle), 1), (bull(2) & small & bear(0) & (c < middle), -1),
             (bull(2) & bull(1) & bull(0) & (c.shift(2) < c.shift(1)) & (c.shift(1) < c), 1),
             (bear(2) & bear(1) & bear(0) & (c.shift(2) > c.shift(1)) & (c.shift(1) > c), -1),
             (bear(1) & bull(0) & (c >= o.shift(1)) & (o <= c.shift(1)), 1), (bull(1) & bear(0) & (o >= c.shift(1)) & (c <= o.shift(1)), -1),
             ((lower > 2 * body(0)) & (upper < body(0)) & down, 1), ((upper > 2 * body(0)) & (lower < body(0)) & ~down, -1)]
    bias = np.select([r.to_numpy() for r, _ in rules], [k for _, k in rules], 0)
    cmf = (((c - l) - (h - c)) / (h - l).clip(lower=1e-9) * v).rolling(20).sum() / v.rolling(20).sum()
    side = lambda cond: np.where(cond, 1, -1)
    volume = side(c > c.shift(1)) * (v / v.shift(1).rolling(20).mean() > 1.5)
    return (2 * bias + 10 * cmf + side(c > c.rolling(20).mean()) + side(c > c.rolling(50).mean()) + volume).where(c.shift(54).notna())


def strength(adj: pd.DataFrame, sector: pd.Series | None) -> pd.DataFrame:
    """Ta pati „stiprumo“ formulė kaip programoje; be sektorių sąrašo – tik palyginimas su visais."""
    rank = lambda x: x.rank(axis=1, pct=True)
    parts = []
    for days in (63, 126, 252):
        change = adj / adj.shift(days) - 1
        parts.append(rank(change))
        if sector is not None:
            parts.append(rank(change - change.T.groupby(sector).transform("mean").T))
    return sum(parts) / len(parts)


def summarize(score, entry, adj, market_entry, market, days: int) -> dict:
    """Vidutinė 5 geriausių grąža per „days“ dienų ir skirtumo patikimumas (Newey–West, nes laikotarpiai persidengia)."""
    future = adj.shift(-1 - days) / entry - 1
    s = score.where(future.notna()).loc[START:]
    s = s[s.notna().sum(axis=1) > 50]
    future = future.loc[s.index].where(s.notna())
    top = future.where(s.rank(axis=1, ascending=False, method="first") <= 5).mean(axis=1) - 2 * COST
    average = future.mean(axis=1)
    spy = (market.shift(-1 - days) / market_entry - 1).loc[s.index]
    x = (top - average).to_numpy()
    e, n = x - x.mean(), len(x)
    variance = e @ e / n + sum(2 * (1 - k / (days + 1)) * (e[k:] @ e[:-k]) / n for k in range(1, days + 1))
    return {"days": days, "top5": top.mean() * 100, "average": average.mean() * 100, "spy": spy.mean() * 100,
            "beats_average": (x > 0).mean() * 100, "t": x.mean() / math.sqrt(variance / n)}


def curve(score, entry, adj, step: int = 21) -> pd.Series:
    """100 $ auga kas mėnesį perkant 5 aukščiausio balo akcijas po lygiai."""
    value, held, out = 100.0, set(), {}
    for i in range(adj.index.searchsorted(START), len(adj) - 1, step):
        best = score.iloc[i].where(entry.iloc[i + 1].notna()).dropna().nlargest(5).index
        value *= 1 - COST * len(held ^ set(best)) / 5
        path = (adj.iloc[i + 1:i + 1 + step][best] / entry.iloc[i + 1][best]).ffill().mean(axis=1) * value
        out |= path.to_dict()
        value, held = path.iloc[-1], set(best)
    return pd.Series(out)


def main() -> None:
    universe = data.load_universe()
    sector = universe.set_index("ticker").sector
    tickers = sorted({*universe.ticker, *LIST_2017, data.MARKET})
    with ThreadPoolExecutor(max_workers=6) as pool:
        frame = pd.concat(pool.map(fetch, tickers))
    wide = {k: frame.pivot(index="date", columns="ticker", values=k) for k in data.PRICE_COLUMNS[2:]}
    entry = (wide["open"] * wide["adj"] / wide["close"]).shift(-1)
    spy, spy_entry = wide["adj"][data.MARKET], entry[data.MARKET]
    rows, curves = [], {}
    for name, members in (("dabartinis", list(universe.ticker)), ("2017", LIST_2017)):
        o, h, l, c, v, a, e = (x[members] for x in (*(wide[k] for k in ("open", "high", "low", "close", "volume", "adj")), entry))
        scores = {"senas": old_score(o, h, l, c, v), "stiprumas": strength(a, sector if name == "dabartinis" else None)}
        ready = a.shift(252).notna()  # abu balai lyginami tomis pačiomis dienomis
        for score_name, s in scores.items():
            rows += [{"list": name, "score": score_name, **summarize(s.where(ready), e, a, spy_entry, spy, d)} for d in (5, 20, 60)]
            curves[f"{name} {score_name}"] = curve(s.where(ready), e.shift(1), a)
        members_mean = (a / a.shift(1)).loc[START:].iloc[2:].mean(axis=1)
        curves[f"{name} visos"] = members_mean.cumprod() * 100
    curves["SPY"] = spy.loc[START:].iloc[1:] / spy_entry.loc[START] * 100
    table = pd.DataFrame(rows).round(2)
    table["until"] = frame.date.max()
    table.to_csv(data.DATA_DIR / "patikra.csv", index=False)
    lines = pd.DataFrame(curves).sort_index().ffill()
    lines.index.name = "date"
    lines.iloc[::5].round(2).to_csv(data.DATA_DIR / "patikra_kreives.csv")
    print(table.to_string(), lines.iloc[-1], (lines / lines.cummax() - 1).min() * 100, sep="\n")


if __name__ == "__main__":
    main()
