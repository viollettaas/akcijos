import datetime as dt

import pandas as pd
import pytest

from akcijos_lib import data
from akcijos_lib.signals import add_indicators, candle_pattern, compute_signals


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
    s = compute_signals(prices, universe)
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
