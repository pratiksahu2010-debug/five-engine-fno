from app.db import MemoryStore
from app.options import snapshot_metrics


def test_memory_store_deduplicates_option_quote_observations():
    store = MemoryStore()
    row = {"signal_id": 12, "instrument_key": "NSE_FO|NIFTY|25000|CE",
           "quote_timestamp": "2026-12-06T04:00:00+00:00", "moneyness": "ATM"}
    assert store.add_option_quote_observations([row, row]) == 1
    assert store.add_option_quote_observations([row]) == 0
    assert len(store.option_quote_observations) == 1


def test_snapshot_metrics_preserves_option_greeks_when_present():
    metrics = snapshot_metrics({"last_price": 100, "timestamp": "2026-12-06T04:00:00+00:00",
        "option_greeks": {"iv": 18.5, "delta": 0.52, "gamma": 0.01, "theta": -4.2, "vega": 7.1}})
    assert metrics["implied_volatility"] == 18.5
    assert metrics["delta"] == 0.52
    assert metrics["theta"] == -4.2
