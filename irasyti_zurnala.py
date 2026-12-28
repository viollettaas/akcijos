"""Kasdien įrašo 5 aukščiausio balo akcijas į zurnalas.csv. Paleidžia GitHub Actions po biržos uždarymo."""
from __future__ import annotations

import pandas as pd

import data
from vertinimas import evaluate


def main() -> None:
    universe = data.load_universe()
    prices = data.fetch_prices([*universe.ticker, data.MARKET, data.VIX])
    fund = data.fetch_fundamentals(list(universe.ticker))
    result = evaluate(prices, fund, universe, data.fetch_fx(list(fund.currency.unique())))
    date = prices[prices.ticker == data.MARKET].date.max()
    journal = data.load_journal()
    if date in set(journal.date):
        print(f"{date} jau įrašyta")
        return
    top = result.dropna(subset=["total"]).head(5)
    if len(top) < 5:
        raise SystemExit("Per mažai duomenų, nieko neįrašyta")
    rows = pd.DataFrame({"date": date, "place": range(1, 6), "ticker": list(top.ticker), "score": top.total.round(1).tolist()})
    pd.concat([journal, rows]).to_csv(data.DATA_DIR / "zurnalas.csv", index=False)
    print(rows.to_string(index=False))


if __name__ == "__main__":
    main()
