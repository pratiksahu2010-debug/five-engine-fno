from datetime import datetime, timezone
from types import SimpleNamespace

from app.option_quote_sampler import OptionQuoteSampler
from app.db import MemoryStore


class Store:
    def __init__(self):
        self.rows = []

    def add_option_quote_observations(self, rows):
        self.rows.extend(rows)
        return len(rows)


def test_sampler_records_new_exchange_quotes_for_all_moneyness_candidates():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quotes = {
        f"KEY_{label}": {
            "exchange_ts_ms": stamp, "received_at_ms": stamp, "ltp": price, "bid": price - 0.1,
            "ask": price + 0.1, "bid_qty": 10, "ask_qty": 12, "volume": 100,
            "book_received_at_ms": stamp,
            "oi": 1000,
        }
        for label, price in (("ATM", 10), ("ITM", 20), ("OTM", 5))
    }
    stream = SimpleNamespace(quote=lambda key: quotes.get(key))
    store = Store()
    sampler = OptionQuoteSampler(stream, store, interval_sec=2)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 1, "module": "A", "symbol": "NIFTY", "side": "LONG",
        "entry": 25000,
        "option_tracking": {"contract_research": {
            label: {"instrument_key": f"KEY_{label}",
                    "status": "SELECTED" if label == "ITM" else "OBSERVATION_ONLY"}
            for label in ("ATM", "ITM", "OTM")
        }},
    }], now=now)

    assert sampler.sample_once(now=now) == 3
    assert sampler.sample_once(now=now) == 0
    assert {row["moneyness"] for row in store.rows} == {"ATM", "ITM", "OTM"}
    assert next(row for row in store.rows if row["moneyness"] == "ITM")["candidate_status"] == "SELECTED"
    assert all(row["spread_pct"] > 0 for row in store.rows)
    assert all(row["book_quote_age_sec"] == 0 for row in store.rows)
    assert all(row["book_received_at"] is not None for row in store.rows)


def test_sampler_retains_disappeared_signal_for_post_close_window():
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: None), store,
                                 post_close_sec=900)
    start = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)
    row = {"id": 8, "option_tracking": {
        "instrument_key": "OPTION_KEY", "selection_status": "SELECTED"
    }}
    sampler.sync_open_signals([row], now=start)
    sampler.sync_open_signals([], now=start)
    assert sampler.diagnostics()["tracked_signals"] == 1
    sampler.sync_open_signals([], now=start.replace(minute=16))
    assert sampler.diagnostics()["tracked_signals"] == 0


def test_sampler_rejects_stale_or_untimestamped_quotes():
    now = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)
    stale_ms = int((now.timestamp() - 60) * 1000)
    stream = SimpleNamespace(quote=lambda _key: {
        "exchange_ts_ms": stale_ms, "received_at_ms": stale_ms, "ltp": 10, "bid": 9.9, "ask": 10.1
    })
    store = Store()
    sampler = OptionQuoteSampler(stream, store, max_quote_age_sec=20)
    sampler.sync_open_signals([{
        "id": 3, "option_tracking": {"instrument_key": "OPTION_KEY"}
    }], now=now)
    assert sampler.sample_once(now=now) == 0
    assert store.rows == []

def test_syncing_hybrid_rows_does_not_close_engine_a_observations():
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: None), store)
    now = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)
    sampler.sync_open_signals([{
        "id": 1, "module": "A",
        "option_tracking": {"instrument_key": "A_KEY"},
    }], module="A", now=now)
    sampler.sync_open_signals([], module="HYBRID", now=now)
    assert sampler.diagnostics()["tracked_signals"] == 1

def test_sampler_rejects_future_dated_quotes():
    now = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)
    future_ms = int((now.timestamp() + 30) * 1000)
    stream = SimpleNamespace(quote=lambda _key: {
        "exchange_ts_ms": future_ms, "received_at_ms": future_ms, "ltp": 10, "bid": 9.9, "ask": 10.1
    })
    store = Store()
    sampler = OptionQuoteSampler(stream, store, max_quote_age_sec=20)
    sampler.sync_open_signals([{
        "id": 4, "option_tracking": {"instrument_key": "OPTION_KEY"}
    }], now=now)
    assert sampler.sample_once(now=now) == 0
    assert store.rows == []


def test_sampler_records_book_changes_when_last_trade_time_is_unchanged():
    trade_ms = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    receive_ms = trade_ms
    quote = {
        "exchange_ts_ms": trade_ms, "received_at_ms": receive_ms,
        "ltp": 10.0, "bid": 9.9, "ask": 10.1, "bid_qty": 10, "ask_qty": 10,
    }
    stream = SimpleNamespace(quote=lambda _key: dict(quote))
    store = Store()
    sampler = OptionQuoteSampler(stream, store)
    now = datetime.fromtimestamp(receive_ms / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 5, "module": "A", "option_tracking": {"instrument_key": "OPTION_KEY"}
    }], module="A", now=now)
    assert sampler.sample_once(now=now) == 1

    # New order-book state arrives, but the last trade timestamp is unchanged.
    quote["received_at_ms"] += 1000
    quote["bid"] = 9.95
    quote["ask"] = 10.05
    later = datetime.fromtimestamp(quote["received_at_ms"] / 1000, tz=timezone.utc)
    assert sampler.sample_once(now=later) == 1
    assert len(store.rows) == 2
    assert store.rows[0]["exchange_trade_timestamp"] == store.rows[1]["exchange_trade_timestamp"]
    assert store.rows[0]["quote_timestamp"] != store.rows[1]["quote_timestamp"]


def test_sampler_retries_same_quote_after_storage_failure():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quote = {"exchange_ts_ms": stamp, "received_at_ms": stamp, "ltp": 10,
             "bid": 9.9, "ask": 10.1}
    class FlakyStore(Store):
        def __init__(self):
            super().__init__()
            self.fail = True
        def add_option_quote_observations(self, rows):
            if self.fail:
                self.fail = False
                raise RuntimeError("temporary database error")
            return super().add_option_quote_observations(rows)

    store = FlakyStore()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 6, "module": "A", "option_tracking": {"instrument_key": "OPTION_KEY"}
    }], module="A", now=now)
    assert sampler.sample_once(now=now) == 0
    assert sampler.sample_once(now=now) == 1
    assert len(store.rows) == 1



def test_sampler_exposes_stale_book_age_separately_from_fresh_ltp():
    now = datetime(2026, 12, 7, 4, 1, tzinfo=timezone.utc)
    receive_ms = int(now.timestamp() * 1000)
    book_ms = receive_ms - 45_000
    quote = {
        "exchange_ts_ms": receive_ms,
        "received_at_ms": receive_ms,
        "book_received_at_ms": book_ms,
        "ltp": 10.0, "bid": 9.9, "ask": 10.1,
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    sampler.sync_open_signals([{
        "id": 7, "module": "A", "option_tracking": {"instrument_key": "OPTION_KEY"}
    }], module="A", now=now)

    assert sampler.sample_once(now=now) == 1
    assert store.rows[0]["quote_age_sec"] == 0
    assert store.rows[0]["book_quote_age_sec"] == 45



def test_sampler_records_executable_book_without_last_trade_price():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quote = {
        "exchange_ts_ms": 0,
        "received_at_ms": stamp,
        "book_received_at_ms": stamp,
        "ltp": None,
        "bid": 9.9,
        "ask": 10.1,
        "bid_qty": 20,
        "ask_qty": 25,
        "volume": 0,
        "oi": 1000,
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 9, "module": "A", "option_tracking": {"instrument_key": "OPTION_KEY"}
    }], module="A", now=now)

    assert sampler.sample_once(now=now) == 1
    row = store.rows[0]
    assert row["ltp"] is None
    assert row["exchange_trade_timestamp"] is None
    assert row["bid"] == 9.9
    assert row["bid_qty"] == 20
    assert row["book_received_at"] is not None



def test_sampler_accepts_depth_only_when_only_one_executable_side_exists():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    for bid, ask, bid_qty, ask_qty in (
        (9.9, None, 20, None),
        (None, 10.1, None, 25),
    ):
        quote = {
            "exchange_ts_ms": 0, "received_at_ms": stamp,
            "book_received_at_ms": stamp, "ltp": None,
            "bid": bid, "ask": ask, "bid_qty": bid_qty, "ask_qty": ask_qty,
        }
        store = Store()
        sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
        now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
        sampler.sync_open_signals([{
            "id": 10, "module": "A", "option_tracking": {"instrument_key": "OPTION_KEY"}
        }], module="A", now=now)
        assert sampler.sample_once(now=now) == 1
        assert len(store.rows) == 1



def test_closed_signal_uses_persisted_exit_confirmation_time_not_sync_time():
    store = Store()
    stamp = datetime(2026, 12, 7, 4, 5, tzinfo=timezone.utc)
    quote_stamp = int((stamp.timestamp() + 2) * 1000)
    stream = SimpleNamespace(quote=lambda _key: {
        "exchange_ts_ms": quote_stamp,
        "received_at_ms": quote_stamp,
        "book_received_at_ms": quote_stamp,
        "ltp": 10.0, "bid": 9.9, "ask": 10.1,
        "bid_qty": 100, "ask_qty": 100,
    })
    sampler = OptionQuoteSampler(stream, store, post_close_sec=900)
    signal = {
        "id": 88, "module": "A", "symbol": "RELIANCE", "side": "LONG",
        "entry": 100.0,
        "option_tracking": {"contract_research": {
            "ITM": {"instrument_key": "ITM_88", "status": "SELECTED"},
            "OTM": {"instrument_key": "OTM_88", "status": "OBSERVATION_ONLY"},
        }},
    }
    sampler.sync_open_signals([signal], module="A", now=stamp)
    # The scanner detects the exit on a later cycle, but supplies the actual
    # completed-candle confirmation timestamp persisted on the signal.
    sampler.mark_signal_closed(signal, stamp)
    assert sampler._signals[88]["closed_at"] == stamp
    assert sampler.sample_once(now=stamp.replace(second=2)) == 2
    # A later scanner sync must not replace the actual close-confirmation time.
    sampler.sync_open_signals([], module="A", now=stamp.replace(minute=7))
    assert sampler._signals[88]["closed_at"] == stamp
    assert sampler.diagnostics()["tracked_signals"] == 1
    assert {row["signal_id"] for row in store.rows} == {88}
    assert {row["instrument_key"] for row in store.rows} == {"ITM_88", "OTM_88"}
    assert all(row["book_received_at"] == (stamp.replace(second=2)).isoformat() for row in store.rows)


def test_two_signals_on_same_underlying_keep_contract_quotes_isolated():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quotes = {
        "RELIANCE_CALL_1": {"exchange_ts_ms": stamp, "received_at_ms": stamp,
                            "book_received_at_ms": stamp, "ltp": 10, "bid": 9.9,
                            "ask": 10.1, "bid_qty": 50, "ask_qty": 50},
        "RELIANCE_PUT_2": {"exchange_ts_ms": stamp, "received_at_ms": stamp,
                           "book_received_at_ms": stamp, "ltp": 20, "bid": 19.9,
                           "ask": 20.1, "bid_qty": 50, "ask_qty": 50},
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda key: quotes.get(key)), store)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([
        {"id": 101, "module": "A", "symbol": "RELIANCE", "side": "LONG",
         "option_tracking": {"instrument_key": "RELIANCE_CALL_1"}},
        {"id": 202, "module": "HYBRID", "symbol": "RELIANCE", "side": "SHORT",
         "option_tracking": {"instrument_key": "RELIANCE_PUT_2"}},
    ], now=now)
    assert sampler.sample_once(now=now) == 2
    pairs = {(row["signal_id"], row["instrument_key"]) for row in store.rows}
    assert pairs == {(101, "RELIANCE_CALL_1"), (202, "RELIANCE_PUT_2")}



def test_duplicate_quote_observation_enriches_missing_order_book_fields():
    store = MemoryStore()
    base = {
        "signal_id": 77, "instrument_key": "OPT_77",
        "quote_timestamp": "2026-12-07T04:00:00+00:00",
        "bid": 10.0, "ask": 10.2, "bid_qty": None, "ask_qty": None,
        "book_received_at": None, "book_quote_age_sec": None,
    }
    enriched = base | {
        "bid_qty": 100, "ask_qty": 120,
        "book_received_at": "2026-12-07T04:00:00+00:00",
        "book_quote_age_sec": 0.0,
    }
    assert store.add_option_quote_observations([base]) == 1
    assert store.add_option_quote_observations([enriched]) == 0
    assert len(store.option_quote_observations) == 1
    saved = store.option_quote_observations[0]
    assert saved["book_received_at"] == enriched["book_received_at"]
    assert saved["bid_qty"] == 100
    assert saved["ask_qty"] == 120


def test_duplicate_quote_observation_never_erases_existing_book_fields():
    store = MemoryStore()
    enriched = {
        "signal_id": 78, "instrument_key": "OPT_78",
        "quote_timestamp": "2026-12-07T04:00:00+00:00",
        "bid": 10.0, "ask": 10.2, "bid_qty": 100, "ask_qty": 120,
        "book_received_at": "2026-12-07T04:00:00+00:00",
        "book_quote_age_sec": 0.0,
    }
    sparse = enriched | {
        "bid_qty": None, "ask_qty": None,
        "book_received_at": None, "book_quote_age_sec": None,
    }
    store.add_option_quote_observations([enriched])
    store.add_option_quote_observations([sparse])
    saved = store.option_quote_observations[0]
    assert saved["book_received_at"] == enriched["book_received_at"]
    assert saved["bid_qty"] == 100
    assert saved["ask_qty"] == 120



def test_sampler_never_labels_untimestamped_ltp_as_a_fresh_trade():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quote = {
        "exchange_ts_ms": 0,
        "received_at_ms": stamp,
        "book_received_at_ms": 0,
        "ltp": 10.0,
        "bid": None,
        "ask": None,
        "bid_qty": None,
        "ask_qty": None,
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 31, "module": "A",
        "option_tracking": {"instrument_key": "OPTION_KEY"},
    }], module="A", now=now)

    assert sampler.sample_once(now=now) == 0
    assert store.rows == []


def test_sampler_rejects_non_finite_depth_but_keeps_valid_trade():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quote = {
        "exchange_ts_ms": stamp,
        "received_at_ms": stamp,
        "book_received_at_ms": stamp,
        "ltp": 10.0,
        "bid": 9.9,
        "ask": 10.1,
        "bid_qty": float("nan"),
        "ask_qty": float("inf"),
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 32, "module": "A",
        "option_tracking": {"instrument_key": "OPTION_KEY"},
    }], module="A", now=now)

    assert sampler.sample_once(now=now) == 1
    row = store.rows[0]
    assert row["ltp"] == 10.0
    assert row["bid_qty"] is None
    assert row["ask_qty"] is None



def test_stale_trade_timestamp_does_not_make_cached_ltp_fresh():
    now = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)
    received = int(now.timestamp() * 1000)
    stale_trade = received - 120_000
    quote = {
        "exchange_ts_ms": stale_trade,
        "received_at_ms": received,
        "book_received_at_ms": received,
        "ltp": 10.0,
        "bid": 9.9,
        "ask": 10.1,
        "bid_qty": 10,
        "ask_qty": 12,
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    sampler.sync_open_signals([{
        "id": 33, "module": "A",
        "option_tracking": {"instrument_key": "OPTION_KEY"},
    }], module="A", now=now)

    assert sampler.sample_once(now=now) == 1
    row = store.rows[0]
    assert row["ltp"] is None
    assert row["bid_qty"] == 10
    assert row["ask_qty"] == 12


def test_fractional_order_book_quantity_is_rejected():
    stamp = int(datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quote = {
        "exchange_ts_ms": 0,
        "received_at_ms": stamp,
        "book_received_at_ms": stamp,
        "ltp": None,
        "bid": 9.9,
        "ask": 10.1,
        "bid_qty": 10.5,
        "ask_qty": 12,
    }
    store = Store()
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: quote), store)
    now = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
    sampler.sync_open_signals([{
        "id": 34, "module": "A",
        "option_tracking": {"instrument_key": "OPTION_KEY"},
    }], module="A", now=now)

    assert sampler.sample_once(now=now) == 1
    row = store.rows[0]
    assert row["ltp"] is None
    assert row["bid_qty"] is None
    assert row["ask_qty"] == 12
