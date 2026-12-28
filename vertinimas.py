"""Akcijų vertinimas: stiprumas prieš rinką, įmonės kokybė, kaina ir rizika. Visi balai nuo 0 iki 100."""
from __future__ import annotations

import datetime as dt
import math

import pandas as pd

import data

MIN_PEERS = 5      # mažesni sektoriai lyginami su visu sąrašu
TAX = 0.21         # JAV pelno mokestis: veiklos pelnas paverčiamas palyginamu su grynuoju
FINANCE = "Finansai"
PILLARS = ("strength", "quality", "value")  # lygūs svoriai: istorija neparodė, kad kuris nors kitas derinys patikimai geresnis


def _wide(prices: pd.DataFrame, column: str) -> pd.DataFrame:
    # VIX ir kitų šalių biržos dirba ir per JAV šventes. Skaičiuojamos tik JAV prekybos dienos, o tarpai užpildomi ankstesne reikšme.
    wide = prices.pivot(index="date", columns="ticker", values=column).sort_index().ffill(limit=5)
    return wide.loc[wide.index.isin(prices.date[prices.ticker == data.MARKET])]


def _rank(s: pd.Series) -> pd.Series:
    return s.rank(pct=True) * 100


def _peer_rank(s: pd.Series, sector: pd.Series) -> pd.Series:
    """Vieta tarp to paties sektoriaus įmonių (100 – geriausia); mažame sektoriuje – tarp visų."""
    size = s.groupby(sector).transform("count")
    return _rank(s).where(size < MIN_PEERS, s.groupby(sector).rank(pct=True) * 100)


def price_metrics(prices: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """Grąža prieš S&P 500 ir sektorių, svyravimas, ATR, 200 d. vidurkis."""
    sector = universe.set_index("ticker").sector
    adj = _wide(prices, "adj").reindex(columns=list(dict.fromkeys([*universe.ticker, data.MARKET])))
    out = pd.DataFrame(index=universe.ticker)
    ranks = []
    for months, days in ((3, 63), (6, 126), (12, 252)):
        change = (adj.iloc[-1] / adj.iloc[-1 - days] - 1) * 100 if len(adj) > days else pd.Series(float("nan"), adj.columns)
        own = change.reindex(universe.ticker)
        versus_sector = own - own.groupby(sector).transform("mean")
        out[f"ret{months}"] = own
        out[f"vs_market{months}"] = own - change[data.MARKET]
        out[f"vs_sector{months}"] = versus_sector
        ranks += [_rank(own), _rank(versus_sector)]
    out["strength"] = pd.concat(ranks, axis=1).mean(axis=1, skipna=False)
    stocks = adj[list(universe.ticker)].tail(253)
    out["volatility"] = stocks.pct_change(fill_method=None).std() * math.sqrt(252) * 100
    out["drawdown"] = (stocks / stocks.cummax() - 1).min() * 100
    out["risk"] = (_rank(-out.volatility) + _rank(out.drawdown)) / 2
    high, low, close = (_wide(prices, c).reindex(columns=universe.ticker) for c in ("high", "low", "close"))
    before = close.shift()
    true_range = pd.concat([high - low, (high - before).abs(), (low - before).abs()]).groupby(level=0).max()
    out["atr"] = true_range.tail(14).mean()
    out["price"] = close.iloc[-1]
    out["above200"] = close.iloc[-1] > close.tail(200).mean() if len(close) >= 200 else None
    return out


def dividend_metrics(prices: pd.DataFrame, tickers: list[str]) -> pd.DataFrame:
    """Dividendai už paskutinius metus. Kelių dienų poslinkis kalendoriuje neprideda ir neatima vienos ketvirčio išmokos."""
    out = pd.DataFrame(index=pd.Index(tickers, name="ticker"), columns=["div_year", "div_yield", "div_count", "div_last", "div_date", "div_special"], dtype=object)
    if "div" not in prices:
        return out
    for ticker, bars in prices[prices.ticker.isin(tickers)].groupby("ticker"):
        paid, last = bars[bars["div"] > 0].sort_values("date"), bars.loc[bars.date.idxmax()]
        # Vienkartinė papildoma išmoka (pvz., Costco) į įprastus metų dividendus neįtraukiama, bet parodoma atskirai.
        # Pasikartojanti didelė suma (pvz., Nvidia) yra padidintas įprastas dividendas, o ne vienkartinis.
        repeated = paid["div"].map(lambda x: paid["div"].between(x * 0.7, x * 1.3).sum() > 1)
        special = (paid["div"] > 3 * paid["div"].median()) & ~repeated & (len(paid) > 3)
        extra, paid = paid[special], paid[~special]
        days = pd.to_datetime(paid.date)
        gap = days.diff().dt.days.median() if len(paid) > 1 else 365
        # Praleidus daugiau nei pusantro įprasto tarpo laikoma, kad išmokos sustabdytos.
        if paid.empty or (pd.Timestamp(last.date) - days.iloc[-1]).days > 1.6 * gap:
            out.loc[ticker, ["div_year", "div_yield", "div_count"]] = [0.0, 0.0, 0]
            continue
        # Metai su 20 dienų atsarga, nes išmokų datos kasmet šiek tiek juda; pernykštė to paties laiko išmoka nebeskaičiuojama.
        year_paid = paid[((pd.Timestamp(last.date) - days).dt.days <= 385) & ((days.iloc[-1] - days).dt.days <= 345)]
        year, count = year_paid["div"].sum(), len(year_paid)
        recent = extra[pd.to_datetime(extra.date) > pd.Timestamp(last.date) - pd.Timedelta(days=365)]
        out.loc[ticker] = [year, year / last.close * 100, count, paid["div"].iloc[-1], paid.date.iloc[-1], recent["div"].sum()]
    return out.astype({"div_special": float, "div_year": float, "div_yield": float, "div_count": float, "div_last": float})


def fundamental_metrics(fund: pd.DataFrame, price: pd.Series, universe: pd.DataFrame, fx: dict[str, float],
                        price_currency: dict[str, str] | None = None) -> pd.DataFrame:
    """Augimas, marža, skola ir kaina. Finansų įmonėms skola ir pinigų srautas nevertinami: ten jie reiškia kitką."""
    sector = universe.set_index("ticker").sector
    f = fund.set_index("ticker").reindex(universe.ticker)
    text = ["currency", "period", "pe_date"]
    f[f.columns.difference(text)] = f[f.columns.difference(text)].astype(float)
    finance = sector == FINANCE
    out = pd.DataFrame(index=universe.ticker)
    out["period"] = f.period
    positive = lambda s: s.where(s > 0)
    out["growth"] = (f.revenue_q / positive(f.revenue_q4) - 1) * 100
    earnings_q, earnings_q4 = f.op_income_q.where(~finance, f.net_income_q), f.op_income_q4.where(~finance, f.net_income_q4)
    # Pelno pokytis lyginamas su pajamomis, nes nuo nuostolio ar nulio procentų skaičiuoti negalima.
    out["profit_change"] = (earnings_q - earnings_q4) / positive(f.revenue_q4) * 100
    out["margin"] = f.op_income_ttm.where(~finance, f.net_income_ttm) / positive(f.revenue_ttm) * 100
    net_debt = (f.debt - f.cash).clip(lower=0)
    out["debt_years"] = (net_debt / positive(f.op_income_ttm)).where(~finance)
    out.loc[~finance & (net_debt > 0) & (f.op_income_ttm <= 0), "debt_years"] = float("inf")

    traded_in = pd.Series(price_currency or {}, dtype=object).reindex(f.index).fillna("USD")
    rate = f.currency.map(fx).astype(float) / traded_in.map(fx).astype(float)
    # Kai ataskaitos kita valiuta, akcija dažniausiai yra depozitoriumo pakvitavimas; nežinant santykio vertės skaičiuoti negalima.
    known = (f.currency == traded_in) | f.index.isin(list(data.ADR_RATIO))
    rate = rate.where(f.currency != traded_in, 1.0).where(known)
    ratio = pd.Series(data.ADR_RATIO, dtype=float).reindex(f.index).fillna(1)
    cap = price.reindex(f.index) * f.shares / ratio * rate
    cap = cap.mask(cap.index == "BRK-B")  # Yahoo akcijas skaičiuoja A klasės vienetais
    out["pe"] = cap / positive(f.net_income_ttm)
    out["loss"] = f.net_income_ttm <= 0
    main_profit = (f.op_income_ttm * (1 - TAX)).where(~finance, f.net_income_ttm)
    out["core_yield"] = main_profit / cap * 100
    out["fcf_yield"] = (f.fcf_ttm / cap * 100).where(~finance)
    # Grynasis pelnas daug didesnis už pagrindinės veiklos pelną: P/E atrodo mažas dėl vienkartinių pajamų.
    out["one_off"] = ~finance & (f.net_income_ttm > 0) & (f.net_income_ttm > 1.15 * f.op_income_ttm)
    # Yahoo jau žino naujesnį ketvirtį (P/E eilutė), bet pačių ataskaitos skaičių dar neįkėlė.
    out["stale"] = f.pe_date.notna() & f.period.notna() & (f.pe_date.astype(str) > f.period.astype(str))
    peer = lambda s: _peer_rank(s, sector)
    quality = pd.concat([peer(out.growth), peer(out.profit_change), peer(out.margin), peer(-out.debt_years)], axis=1)
    out["quality"] = quality.mean(axis=1).where(quality.notna().sum(axis=1) >= 2)
    out["value"] = pd.concat([peer(out.core_yield), peer(out.fcf_yield)], axis=1).mean(axis=1)
    return out


def evaluate(prices: pd.DataFrame, fund: pd.DataFrame, universe: pd.DataFrame, fx: dict[str, float],
             price_currency: dict[str, str] | None = None) -> pd.DataFrame:
    """Bendras balas – stiprumo, kokybės ir kainos vidurkis. Trūkstant bent vieno, bendro balo nėra."""
    p = price_metrics(prices, universe)
    out = p.join(fundamental_metrics(fund, p.price, universe, fx, price_currency))
    out = out.join(dividend_metrics(prices, list(universe.ticker)))
    out["total"] = out[list(PILLARS)].mean(axis=1, skipna=False)
    out = universe.set_index("ticker")[["name", "sector"]].join(out).sort_values("total", ascending=False, kind="stable")
    out["place"] = out.total.rank(ascending=False, method="first")
    return out.reset_index()


def risk_plan(price: float, atr: float, account: float, risk_pct: float, max_position_pct: float = 20) -> dict:
    """Stop – 2 įprasti dienos svyravimai žemiau kainos. Kiekis toks, kad suveikus stop būtų prarasta ne daugiau nei leista."""
    distance = min(2 * atr, price)
    by_risk = account * risk_pct / 100 / distance
    by_size = account * max_position_pct / 100 / price
    shares = math.floor(min(by_risk, by_size) + 1e-9)
    return {"stop": price - distance, "stop_pct": distance / price * 100, "shares": shares, "cost": shares * price,
            "loss": shares * distance, "capped": by_size < by_risk}


def market_background(prices: pd.DataFrame, universe: pd.DataFrame) -> dict:
    spy = prices[prices.ticker == data.MARKET].sort_values("date")
    vix = prices[prices.ticker == data.VIX].sort_values("date")
    close = _wide(prices, "close").reindex(columns=universe.ticker)
    average = spy.close.tail(200).mean() if len(spy) >= 200 else float("nan")
    return {"spy_gap": (spy.close.iloc[-1] / average - 1) * 100 if len(spy) else float("nan"),
            "vix": vix.close.iloc[-1] if len(vix) else float("nan"),
            "breadth": (close.iloc[-1] > close.tail(200).mean()).mean() * 100 if len(close) >= 200 else float("nan")}


def days_to(date: str | None, today: dt.date) -> int | None:
    if not date:
        return None
    left = (dt.date.fromisoformat(date) - today).days
    return left if left >= 0 else None


def journal_results(journal: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    """Kiekvienos dienos penketuko vidutinė grąža nuo kitos dienos atidarymo iki dabar, palyginti su S&P 500."""
    adj = _wide(prices, "adj")
    opens = _wide(prices, "open") * adj / _wide(prices, "close")
    rows = []
    for date, picks in journal.groupby("date"):
        later = adj.index[adj.index > date]
        tickers = [t for t in picks.sort_values("place").ticker if t in adj]
        row = {"date": date, "tickers": ", ".join(picks.sort_values("place").ticker), "days": len(later), "picks": None, "market": None}
        if len(later) and tickers and date >= adj.index[0]:
            change = lambda t: (adj[t].iloc[-1] / opens.at[later[0], t] - 1) * 100
            row |= {"picks": pd.Series([change(t) for t in tickers]).mean(), "market": change(data.MARKET)}
        rows.append(row)
    out = pd.DataFrame(rows, columns=["date", "tickers", "days", "picks", "market"])
    out[["picks", "market"]] = out[["picks", "market"]].astype(float)
    out["difference"] = out.picks - out.market
    return out.sort_values("date", ascending=False).reset_index(drop=True)
