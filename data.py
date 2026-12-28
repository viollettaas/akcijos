"""Duomenų šaltiniai: Yahoo Finance (kainos, naujienos) ir Alpha Vantage (sandoriai, judėjimai)."""
from __future__ import annotations

import csv
import datetime as dt
import io
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

DATA_DIR = Path(__file__).resolve().parent
NEW_YORK = ZoneInfo("America/New_York")
VILNIUS = ZoneInfo("Europe/Vilnius")
YAHOO = "https://query1.finance.yahoo.com"
HEADERS = {"User-Agent": "Mozilla/5.0"}
PRICE_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume", "adj", "div"]
HISTORY_DAYS = 420  # 12 mėn. grąžai ir 200 d. vidurkiui
MARKET, VIX = "SPY", "^VIX"


class DataError(Exception):
    """Klaida, kurios tekstą saugu rodyti naudotojui (jame nėra API rakto)."""


def load_universe() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "universe.csv", keep_default_na=False)


def _in_progress_day(now: dt.datetime) -> str | None:
    """Šiandienos data Niujorke, kol biržos diena dar nesibaigusi (iki 16:10)."""
    local = now.astimezone(NEW_YORK)
    return local.strftime("%Y-%m-%d") if (local.hour, local.minute) < (16, 10) else None


def parse_chart(ticker: str, result: dict, now: dt.datetime, days: int = HISTORY_DAYS) -> list[list]:
    """Yahoo atsakymą paverčia dienos žvakėmis, be dar nesibaigusios dienos."""
    meta, quote = result["meta"], result["indicators"]["quote"][0]
    tz = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
    day = lambda ts: dt.datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")
    skip = _in_progress_day(now)
    adjusted = (result["indicators"].get("adjclose") or [{}])[0].get("adjclose") or []
    paid = {day(d["date"]): d["amount"] for d in ((result.get("events") or {}).get("dividends") or {}).values()}
    bars = {}
    for i, ts in enumerate(result["timestamp"]):
        o, h, l, c, v = (quote[k][i] for k in ("open", "high", "low", "close", "volume"))
        date = day(ts)
        # Paskutinės dienos uždarymo kainos Yahoo sąraše kartais dar nebūna, nors ji jau yra „meta“ dalyje.
        if c is None and meta.get("regularMarketTime") and day(meta["regularMarketTime"]) == date:
            c = meta.get("regularMarketPrice")
        if date == skip or None in (o, h, l, c, v):
            continue
        # „adj“ – uždarymo kaina, pakoreguota dėl dividendų: jos reikia teisingai grąžai.
        a = adjusted[i] if i < len(adjusted) and adjusted[i] is not None else c
        bars[date] = [ticker, date, o, h, l, c, int(v), a, paid.get(date, 0.0)]
    return [bars[d] for d in sorted(bars)][-days:]


def _fetch_chart(ticker: str) -> dict | None:
    for attempt in range(3):
        try:
            r = requests.get(f"{YAHOO}/v8/finance/chart/{ticker}", params={"range": "2y", "interval": "1d", "events": "div"},
                             headers=HEADERS, timeout=15)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()["chart"]["result"][0]
        except (requests.RequestException, KeyError, TypeError, IndexError, ValueError):
            if attempt < 2:
                time.sleep(1 + attempt)
    return None


def _fetch_one(ticker: str, now: dt.datetime) -> list[list]:
    result = _fetch_chart(ticker)
    try:
        return parse_chart(ticker, result, now) if result else []
    except (KeyError, TypeError, IndexError, ValueError):
        return []


def fetch_stock(ticker: str) -> tuple[pd.DataFrame, str]:
    """Bet kurios Yahoo žinomos akcijos kainos ir jų valiuta."""
    result = _fetch_chart(ticker)
    try:
        rows = parse_chart(ticker, result, dt.datetime.now(dt.timezone.utc)) if result else []
    except (KeyError, TypeError, IndexError, ValueError):
        rows = []
    if not rows:
        raise DataError("Šios akcijos kainų Yahoo Finance dabar neduoda.")
    return pd.DataFrame(rows, columns=PRICE_COLUMNS), result["meta"].get("currency") or ""


SECTORS = {"Technology": "Technologijos", "Communication Services": "Ryšiai", "Consumer Cyclical": "Vartojimas",
           "Consumer Defensive": "Būtinieji", "Financial Services": "Finansai", "Financial": "Finansai", "Healthcare": "Sveikata",
           "Industrials": "Pramonė", "Energy": "Energetika", "Utilities": "Komunalinės", "Basic Materials": "Žaliavos",
           "Real Estate": "Nekilnojamasis turtas"}


def parse_search(body: dict) -> list[dict]:
    return [{"ticker": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"], "exchange": q.get("exchDisp") or "",
             "sector": SECTORS.get(q.get("sector"), "Kita"), "fund": q["quoteType"] == "ETF"}
            for q in body.get("quotes") or [] if q.get("symbol") and q.get("quoteType") in ("EQUITY", "ETF")]


def search_stocks(query: str) -> list[dict]:
    """Paieška pagal pavadinimą ar simbolį visose Yahoo žinomose biržose."""
    try:
        r = requests.get(f"{YAHOO}/v1/finance/search", params={"q": query, "quotesCount": 10, "newsCount": 0}, headers=HEADERS, timeout=15)
        r.raise_for_status()
        return parse_search(r.json())
    except (requests.RequestException, ValueError):
        raise DataError("Paieška dabar neveikia: Yahoo Finance neatsako.") from None


def fetch_prices(tickers: list[str]) -> pd.DataFrame:
    """Visų akcijų dienos kainos. Meta DataError, jei Yahoo neatsakė apie daugumą akcijų."""
    now = dt.datetime.now(dt.timezone.utc)
    with ThreadPoolExecutor(max_workers=6) as pool:
        parts = list(pool.map(lambda t: _fetch_one(t, now), tickers))
    if sum(bool(p) for p in parts) < len(tickers) * 0.8:
        raise DataError("Yahoo Finance dabar neatsako.")
    return pd.DataFrame([row for p in parts for row in p], columns=PRICE_COLUMNS)


def load_price_snapshot() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "prices.csv", keep_default_na=False)


# Įmonių finansai. Yahoo „TotalRevenue“ nebegrąžina, todėl imamos „OperatingRevenue“.
FACTS = {"revenue": "OperatingRevenue", "op_income": "OperatingIncome", "net_income": "NetIncomeCommonStockholders",
         "fcf": "FreeCashFlow"}
BALANCE = {"debt": "TotalDebt", "cash": "CashAndCashEquivalents", "shares": "OrdinarySharesNumber", "pe_reported": "PeRatio"}
FUND_COLUMNS = ["ticker", "currency", "period", *[f"{k}_ttm" for k in FACTS], *[f"{k}_q" for k in FACTS],
                *[f"{k}_q4" for k in FACTS], *BALANCE, "pe_date"]
# Kiek įmonės akcijų atitinka vienas JAV biržoje prekiaujamas vertybinis popierius.
ADR_RATIO = {"TSM": 5, "ASML": 1, "NVO": 1}


def parse_fundamentals(ticker: str, body: dict) -> dict:
    """Paskutiniai 12 mėn. (ttm), paskutinis ketvirtis (q) ir tas pats ketvirtis prieš metus (q4)."""
    series, currency = {}, ""
    for r in body["timeseries"]["result"]:
        kind = r["meta"]["type"][0]
        points = {x["asOfDate"]: x for x in r.get(kind) or [] if x}
        series[kind] = {d: float(points[d]["reportedValue"]["raw"]) for d in sorted(points)}
        if kind == "trailingNetIncomeCommonStockholders" and points:
            currency = points[max(points)].get("currencyCode") or ""
    row = dict.fromkeys(FUND_COLUMNS) | {"ticker": ticker, "currency": currency}
    income = series.get("trailingNetIncomeCommonStockholders") or {}
    row["period"] = max(income, default=None)
    for name, field in FACTS.items():
        trailing, quarters = series.get(f"trailing{field}") or {}, series.get(f"quarterly{field}") or {}
        # Visi 12 mėn. skaičiai turi būti to paties laikotarpio.
        row[f"{name}_ttm"] = trailing.get(row["period"])
        if quarters:
            last = max(quarters)
            row[f"{name}_q"] = quarters[last]
            year_ago = [d for d in quarters if 350 <= (dt.date.fromisoformat(last) - dt.date.fromisoformat(d)).days <= 380]
            row[f"{name}_q4"] = quarters[year_ago[0]] if year_ago else None
    for name, field in BALANCE.items():
        values = series.get(f"quarterly{field}") or {}
        row[name] = values[max(values)] if values else None
        if name == "pe_reported":
            row["pe_date"] = max(values, default=None)
    return row


def _fetch_fundamentals_one(ticker: str) -> dict | None:
    kinds = [p + f for f in FACTS.values() for p in ("trailing", "quarterly")] + [f"quarterly{f}" for f in BALANCE.values()]
    for attempt in range(3):
        try:
            r = requests.get(f"{YAHOO}/ws/fundamentals-timeseries/v1/finance/timeseries/{ticker}", headers=HEADERS, timeout=20,
                             params={"symbol": ticker, "type": ",".join(kinds), "period1": int(time.time()) - 800 * 86400,
                                     "period2": int(time.time())})
            r.raise_for_status()
            return parse_fundamentals(ticker, r.json())
        except (requests.RequestException, KeyError, TypeError, IndexError, ValueError):
            if attempt < 2:
                time.sleep(1 + attempt)
    return None


def fetch_fundamentals(tickers: list[str]) -> pd.DataFrame:
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = [r for r in pool.map(_fetch_fundamentals_one, tickers) if r and r["period"]]
    if len(rows) < len(tickers) * 0.8:
        raise DataError("Yahoo Finance dabar neatiduoda įmonių finansų.")
    return pd.DataFrame(rows, columns=FUND_COLUMNS)


def load_fundamentals_snapshot() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "finansai.csv", keep_default_na=False, na_values=[""])


def fetch_fx(currencies: list[str]) -> dict[str, float]:
    """Kiek užsienio valiutos vienetų kainuoja 1 USD."""
    rates = {"USD": 1.0}
    for c in sorted(set(currencies) - {"USD", ""}):
        bars = _fetch_one(f"{c}=X", dt.datetime.now(dt.timezone.utc))
        if bars:
            rates[c] = float(bars[-1][5])
    return rates


def load_earnings_snapshot() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "rezultatu_datos.csv", keep_default_na=False)


def parse_earnings(text: str) -> pd.DataFrame:
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "reportDate" not in rows[0]:
        raise DataError("Alpha Vantage neatsiuntė rezultatų kalendoriaus.")
    frame = pd.DataFrame([{"ticker": r["symbol"].replace(".", "-"), "date": r["reportDate"]} for r in rows if r["reportDate"]])
    return frame.sort_values("date").drop_duplicates("ticker").reset_index(drop=True)


def fetch_earnings(key: str) -> pd.DataFrame:
    """Visų įmonių artimiausios ataskaitos viena užklausa."""
    try:
        r = requests.get("https://www.alphavantage.co/query", timeout=30,
                         params={"function": "EARNINGS_CALENDAR", "horizon": "3month", "apikey": key})
        r.raise_for_status()
    except requests.RequestException:
        raise DataError("Alpha Vantage neatsako.") from None
    return parse_earnings(r.text)


def load_journal() -> pd.DataFrame:
    path = DATA_DIR / "zurnalas.csv"
    return pd.read_csv(path, keep_default_na=False) if path.exists() else pd.DataFrame(columns=["date", "place", "ticker", "score"])


def parse_news(items: list[dict]) -> list[dict]:
    rows = []
    for n in items:
        url = str(n.get("link") or "")
        if not n.get("title") or not n.get("providerPublishTime") or not url.startswith("https://"):
            continue
        rows.append({"time": dt.datetime.fromtimestamp(n["providerPublishTime"], VILNIUS),
                     "source": n.get("publisher") or "", "title": n["title"], "url": url,
                     "tickers": [t for t in n.get("relatedTickers") or [] if not t.startswith("^")]})
    return sorted(rows, key=lambda r: r["time"], reverse=True)


def fetch_news(query: str, count: int = 12) -> list[dict]:
    try:
        r = requests.get(f"{YAHOO}/v1/finance/search", params={"q": query, "newsCount": count, "quotesCount": 0},
                         headers=HEADERS, timeout=15)
        r.raise_for_status()
        return parse_news(r.json().get("news") or [])
    except (requests.RequestException, ValueError):
        raise DataError("Nepavyko įkelti naujienų iš Yahoo Finance.") from None


def _alpha_vantage(function: str, key: str, **params) -> dict:
    # Klaidos perrašomos, nes „requests“ klaidos tekste būtų visas adresas kartu su raktu.
    try:
        r = requests.get("https://www.alphavantage.co/query", params={"function": function, "apikey": key, **params},
                         timeout=30)
        r.raise_for_status()
        body = r.json()
    except (requests.RequestException, ValueError):
        raise DataError("Alpha Vantage neatsako.") from None
    if not isinstance(body, dict):
        raise DataError("Netikėtas Alpha Vantage atsakymas.")
    if any(k in body for k in ("Information", "Note", "Error Message")):
        raise DataError("Alpha Vantage užklausos neįvykdė: greičiausiai išnaudotas nemokamas 25 užklausų "
                        "dienos limitas arba neteisingas raktas.")
    return body


def _number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _money(value) -> str:
    v = _number(value)
    return f"{v / 1e6:.1f} mln." if v >= 1e6 else f"{v / 1e3:.0f} tūkst."


def parse_congress(body: dict) -> pd.DataFrame:
    action = lambda s: "pirko" if any(w in s.upper() for w in ("BUY", "PURCHASE")) else (
        "pardavė" if any(w in s.upper() for w in ("SALE", "SELL")) else s)
    rows = [{"Sandorio data": t.get("transaction_date") or "", "Politikas": t.get("politician_canonical") or t.get("politician") or "",
             "Partija": t.get("party") or "", "Rūmai": t.get("chamber") or "",
             "Veiksmas": action(t.get("transaction_type") or ""),
             "Suma, $": f"{_money(t.get('amount_min'))} – {_money(t.get('amount_max'))}",
             "Paskelbta": t.get("filed_date") or ""} for t in body.get("trades") or []]
    rows.sort(key=lambda r: r["Sandorio data"], reverse=True)
    return pd.DataFrame(rows[:30])


# SEC „Form 4“ sandorių kodai. Tikri pirkimai ir pardavimai rinkoje yra tik P ir S.
INSIDER_CODES = {"P": "pirko", "S": "pardavė", "A": "gavo kaip atlygį", "M": "konvertavo opcionus ar RSU", "F": "atskaityta mokesčiams",
                 "G": "dovanojo", "D": "grąžino įmonei", "C": "konvertavo"}


def parse_insiders(body: dict) -> pd.DataFrame:
    rows = [{"Data": t.get("transaction_date") or "", "Asmuo": t.get("executive") or "", "Pareigos": t.get("executive_title") or "",
             "Veiksmas": INSIDER_CODES.get(t.get("acquisition_or_disposal"), t.get("acquisition_or_disposal") or ""),
             "Vertybinis popierius": t.get("security_type") or "",
             "Akcijų": _number(t.get("shares")), "Kaina, $": _number(t.get("share_price")) or None}
            for t in body.get("data") or []]
    rows.sort(key=lambda r: r["Data"], reverse=True)
    return pd.DataFrame(rows[:30])


def parse_movers(body: dict) -> pd.DataFrame:
    rows = []
    for field, label in (("most_actively_traded", "Aktyviausios"), ("top_gainers", "Labiausiai kilo"),
                         ("top_losers", "Labiausiai krito")):
        for r in (body.get(field) or [])[:5]:
            rows.append({"Kategorija": label, "Akcija": r["ticker"], "Kaina, $": _number(r["price"]),
                         "Pokytis, %": _number(str(r["change_percentage"]).rstrip("%")), "Apyvarta": _number(r["volume"])})
    return pd.DataFrame(rows)


def fetch_congress(symbol: str, key: str) -> pd.DataFrame:
    return parse_congress(_alpha_vantage("CONGRESS_TRADES", key, symbol=symbol))


def fetch_insiders(symbol: str, key: str) -> pd.DataFrame:
    return parse_insiders(_alpha_vantage("INSIDER_TRANSACTIONS", key, symbol=symbol))


def fetch_movers(key: str) -> pd.DataFrame:
    return parse_movers(_alpha_vantage("TOP_GAINERS_LOSERS", key))
