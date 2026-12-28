import datetime as dt

import pandas as pd
import pytest

import data
import vertinimas
from signals import add_indicators, candle_pattern, compute_signals


def ts(day, hour=14, minute=30):
    return int(dt.datetime(2026, 12, day, hour, minute, tzinfo=dt.timezone.utc).timestamp())


def chart(close, market_ts):
    n = len(close)
    return {"meta": {"exchangeTimezoneName": "America/New_York", "regularMarketTime": market_ts, "regularMarketPrice": 134.93},
            "timestamp": [ts(d) for d in (21, 22, 23)][:n],
            "indicators": {"quote": [{"open": [1.0] * n, "high": [2.0] * n, "low": [0.5] * n, "close": close, "volume": [10] * n}]}}


def test_missing_last_close_comes_from_meta():
    now = dt.datetime(2026, 12, 23, 12, tzinfo=dt.timezone.utc)
    bars = data.parse_chart("NVDA", chart([141.44, None], ts(22, 21, 0)), now)
    assert [(b[1], b[5]) for b in bars] == [("2026-12-21", 141.44), ("2026-12-22", 134.93)]


def test_live_price_never_fills_an_older_day_and_open_day_is_dropped():
    now = dt.datetime(2026, 12, 23, 16, tzinfo=dt.timezone.utc)
    bars = data.parse_chart("NVDA", chart([141.44, None, 130.0], ts(23, 16, 0)), now)
    assert [b[1] for b in bars] == ["2026-12-21"]


def test_api_key_never_reaches_the_error_text(monkeypatch):
    def fail(*a, **k):
        raise data.requests.ConnectionError("https://www.alphavantage.co/query?apikey=SLAPTAS")
    monkeypatch.setattr(data.requests, "get", fail)
    with pytest.raises(data.DataError) as e:
        data.fetch_movers("SLAPTAS")
    assert "SLAPTAS" not in str(e.value) and e.value.__suppress_context__


def test_bullish_engulfing():
    rows = [(10, 11, 9, 10.5)] * 4 + [(10, 10.2, 8.8, 9), (8.9, 10.6, 8.8, 10.4)]
    assert candle_pattern(pd.DataFrame(rows, columns=["open", "high", "low", "close"])) == ("Bulių apžioja", 1)


def test_snapshot_gives_ranked_signals_and_sane_rsi():
    prices, universe = data.load_price_snapshot(), data.load_universe()
    s = compute_signals(prices.groupby("ticker", sort=False).tail(100), universe)
    assert len(s) == len(universe) and s.score.is_monotonic_decreasing
    rsi = add_indicators(prices[prices.ticker == s.ticker[0]]).rsi
    assert rsi.iloc[:14].isna().all() and rsi.iloc[14:].between(0, 100).all()


def test_congress_rows():
    df = data.parse_congress({"trades": [{"politician_canonical": "Dan Newhouse", "party": "R", "chamber": "HOUSE", "transaction_type": "BUY",
                                          "transaction_date": "2026-12-11", "filed_date": "2026-12-18", "amount_min": "1001.00", "amount_max": "15000.00"}]})
    assert df.iloc[0]["Veiksmas"] == "pirko" and df.iloc[0]["Suma, $"] == "1 tūkst. – 15 tūkst."


def test_insider_codes():
    df = data.parse_insiders({"data": [{"transaction_date": "2026-12-15", "acquisition_or_disposal": "F", "shares": "125.0", "share_price": "327.68"},
                                       {"transaction_date": "2026-12-16", "acquisition_or_disposal": "S", "shares": "114.0", "share_price": ""}]})
    assert list(df["Veiksmas"]) == ["pardavė", "atskaityta mokesčiams"]


def evaluation(**kw):
    prices, universe = data.load_price_snapshot(), data.load_universe()
    fund = data.load_fundamentals_snapshot()
    return vertinimas.evaluate(prices, fund, universe, {"USD": 1.0, "TWD": 33.05, "EUR": 0.937, "DKK": 7.0}, **kw).set_index("ticker")


def test_evaluation_scale_and_missing_parts():
    r = evaluation()
    assert r[["strength", "quality", "value", "risk", "total"]].stack().dropna().between(0, 100).all()
    assert pd.isna(r.total["BRK-B"]) and r.total.notna().sum() == 101
    assert r.total["COP"] == pytest.approx(r.loc["COP", ["strength", "quality", "value"]].mean())


def test_pe_matches_published_values():
    # 2026-12-24 kainos; stockanalysis.com ir Yahoo puslapis rodė GOOGL 15,32 ir TSM 22,56 (kursas ten kiek kitoks).
    r = evaluation()
    assert r.pe["GOOGL"] == pytest.approx(15.32, abs=0.1) and r.pe["TSM"] == pytest.approx(22.56, rel=0.06)
    assert r.one_off["GOOGL"] and r.stale["MU"] and r.loss["GILD"]


def test_returns_use_no_future_prices():
    prices, universe = data.load_price_snapshot(), data.load_universe()
    cut = sorted(prices.date.unique())[-10]
    past = prices[prices.date <= cut]
    changed = prices.assign(adj=prices.adj.where(prices.date <= cut, 1.0))
    a = vertinimas.price_metrics(past, universe)
    b = vertinimas.price_metrics(changed[changed.date <= cut], universe)
    pd.testing.assert_frame_equal(a, b)
    nvda = past[past.ticker == "NVDA"].adj
    assert a.ret3["NVDA"] == pytest.approx((nvda.iloc[-1] / nvda.iloc[-64] - 1) * 100)


def test_risk_plan_limits():
    p = vertinimas.risk_plan(100, 5, 10000, 1)
    assert (p["stop"], p["shares"], p["loss"], p["capped"]) == (90, 10, 100, False)
    p = vertinimas.risk_plan(100, 1, 10000, 1)
    assert p["shares"] == 20 and p["capped"]
    assert vertinimas.risk_plan(760, 55, 1000, 1)["shares"] == 0


def test_journal_starts_from_next_open():
    rows = [(t, d, o, 0, 0, c, 1, c) for t, k in (("A", 1), ("SPY", 2)) for d, o, c in
            (("2026-01-01", 1 * k, 1 * k), ("2026-01-02", 10, 11), ("2026-01-05", 11, 12 if t == "A" else 11))]
    prices = pd.DataFrame(rows, columns=data.PRICE_COLUMNS)
    log = vertinimas.journal_results(pd.DataFrame({"date": ["2026-01-01", "2026-01-05"], "place": 1, "ticker": "A", "score": 90}), prices)
    assert log.days.tolist() == [0, 2] and log.picks[1] == pytest.approx(20) and log.difference[1] == pytest.approx(10) and pd.isna(log.picks[0])


def test_search_and_calendar():
    found = data.parse_search({"quotes": [{"symbol": "RACE", "quoteType": "EQUITY", "shortname": "Ferrari", "sector": "Consumer Cyclical"},
                                          {"symbol": "X=F", "quoteType": "FUTURE"}]})
    assert [(f["ticker"], f["sector"]) for f in found] == [("RACE", "Vartojimas")]
    e = data.parse_earnings("symbol,reportDate\nBRK.B,2027-02-20\nBRK.B,2027-01-01\n")
    assert e.to_dict("records") == [{"ticker": "BRK-B", "date": "2027-01-01"}]
    with pytest.raises(data.DataError):
        data.parse_earnings('{"Information": "limit"}')
