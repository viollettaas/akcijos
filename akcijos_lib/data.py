"""Duomenų šaltiniai: Yahoo Finance (kainos, naujienos) ir Alpha Vantage (sandoriai, judėjimai)."""
from __future__ import annotations

import datetime as dt
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
NEW_YORK = ZoneInfo("America/New_York")
VILNIUS = ZoneInfo("Europe/Vilnius")
YAHOO = "https://query1.finance.yahoo.com"
HEADERS = {"User-Agent": "Mozilla/5.0"}
PRICE_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]


class DataError(Exception):
    """Klaida, kurios tekstą saugu rodyti naudotojui (jame nėra API rakto)."""


def load_universe() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "universe.csv", keep_default_na=False)


def _in_progress_day(now: dt.datetime) -> str | None:
    """Šiandienos data Niujorke, kol biržos diena dar nesibaigusi (iki 16:10)."""
    local = now.astimezone(NEW_YORK)
    return local.strftime("%Y-%m-%d") if (local.hour, local.minute) < (16, 10) else None


def parse_chart(ticker: str, result: dict, now: dt.datetime, days: int = 100) -> list[list]:
    """Yahoo atsakymą paverčia dienos žvakėmis, be dar nesibaigusios dienos."""
    meta, quote = result["meta"], result["indicators"]["quote"][0]
    tz = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
    day = lambda ts: dt.datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")
    skip = _in_progress_day(now)
    bars = {}
    for i, ts in enumerate(result["timestamp"]):
        o, h, l, c, v = (quote[k][i] for k in ("open", "high", "low", "close", "volume"))
        date = day(ts)
        # Paskutinės dienos uždarymo kainos Yahoo sąraše kartais dar nebūna, nors ji jau yra „meta“ dalyje.
        if c is None and meta.get("regularMarketTime") and day(meta["regularMarketTime"]) == date:
            c = meta.get("regularMarketPrice")
        if date == skip or None in (o, h, l, c, v):
            continue
        bars[date] = [ticker, date, o, h, l, c, int(v)]
    return [bars[d] for d in sorted(bars)][-days:]


def _fetch_one(ticker: str, now: dt.datetime) -> list[list]:
    for attempt in range(3):
        try:
            r = requests.get(f"{YAHOO}/v8/finance/chart/{ticker}", params={"range": "6mo", "interval": "1d"},
                             headers=HEADERS, timeout=15)
            r.raise_for_status()
            return parse_chart(ticker, r.json()["chart"]["result"][0], now)
        except (requests.RequestException, KeyError, TypeError, IndexError, ValueError):
            if attempt < 2:
                time.sleep(1 + attempt)
    return []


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
