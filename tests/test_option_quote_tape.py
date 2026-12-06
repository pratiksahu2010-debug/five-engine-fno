from app.db import MemoryStore
from app.options import snapshot_metrics, stream_quote_snapshot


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


def test_stream_quote_uses_receipt_time_for_freshness_and_keeps_trade_time():
    received_ms = 1796616000000
    trade_ms = received_ms - 120000
    metrics = snapshot_metrics(stream_quote_snapshot({
        "ltp": 100, "exchange_ts_ms": trade_ms, "received_at_ms": received_ms,
        "bid": 99.9, "ask": 100.1, "bid_qty": 20, "ask_qty": 25,
    }), now_epoch=received_ms / 1000)
    assert metrics["quote_age_sec"] == 0
    assert metrics["quote_timestamp"] == received_ms
    assert metrics["exchange_trade_timestamp"] == trade_ms


def test_quote_tape_keeps_multiple_book_updates_for_one_last_trade():
    store = MemoryStore()
    base = {"signal_id": 21, "instrument_key": "NSE_FO|TEST|CE",
            "moneyness": "ATM", "exchange_trade_timestamp": "2026-12-06T04:00:00+00:00"}
    first = {**base, "quote_timestamp": "2026-12-06T04:00:00.100+00:00"}
    second = {**base, "quote_timestamp": "2026-12-06T04:00:00.250+00:00"}
    assert store.add_option_quote_observations([first, second]) == 2
    assert len(store.option_quote_observations) == 2
