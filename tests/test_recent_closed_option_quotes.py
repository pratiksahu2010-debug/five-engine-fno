from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from app.db import MemoryStore, PostgresStore
from app.option_quote_sampler import OptionQuoteSampler


class QuoteStore:
    def __init__(self):
        self.rows = []

    def add_option_quote_observations(self, rows):
        self.rows.extend(rows)
        return len(rows)


def test_memory_store_returns_only_recent_closed_option_signals():
    now = datetime.now(timezone.utc)
    day = now.date()
    store = MemoryStore()
    store.rows.extend([
        {
            "id": 1, "module": "A", "trade_day": day, "status": "SL",
            "closed_at": now - timedelta(minutes=2),
            "option_tracking": {"instrument_key": "A_RECENT"},
        },
        {
            "id": 2, "module": "A", "trade_day": day, "status": "TP2",
            "closed_at": now - timedelta(minutes=20),
            "option_tracking": {"instrument_key": "A_OLD"},
        },
        {
            "id": 3, "module": "A", "trade_day": day, "status": "OPEN",
            "closed_at": None,
            "option_tracking": {"instrument_key": "A_OPEN"},
        },
        {
            "id": 4, "module": "HYBRID", "trade_day": day, "status": "SL",
            "closed_at": now - timedelta(minutes=2),
            "option_tracking": {"instrument_key": "H_RECENT"},
        },
    ])

    rows = store.recently_closed_signals(
        day, module="A", since=now - timedelta(minutes=15),
    )
    assert [row["id"] for row in rows] == [1]


def test_sampler_restores_post_close_tracking_from_persisted_signal():
    now = datetime.now(timezone.utc)
    stamp_ms = int(now.timestamp() * 1000)
    closed_at = now - timedelta(seconds=2)
    quote = {
        "exchange_ts_ms": 0,
        "received_at_ms": stamp_ms,
        "book_received_at_ms": stamp_ms,
        "ltp": None,
        "bid": 9.9,
        "ask": 10.1,
        "bid_qty": 100,
        "ask_qty": 120,
    }
    store = QuoteStore()
    sampler = OptionQuoteSampler(
        SimpleNamespace(quote=lambda _key: quote), store, post_close_sec=900,
    )
    closed_signal = {
        "id": 77,
        "module": "A",
        "symbol": "RELIANCE",
        "side": "LONG",
        "entry": 100.0,
        "closed_at": closed_at,
        "option_tracking": {
            "contract_research": {
                "ITM": {
                    "instrument_key": "ITM_77",
                    "status": "SELECTED",
                },
            },
        },
    }

    sampler.sync_recently_closed_signals([closed_signal], now=now)
    assert sampler._signals[77]["closed_at"] == closed_at
    assert sampler.sample_once(now=now) == 1
    assert store.rows[0]["signal_id"] == 77
    assert store.rows[0]["instrument_key"] == "ITM_77"
    assert store.rows[0]["book_received_at"] is not None


def test_sampler_does_not_restore_expired_or_future_close_times():
    now = datetime.now(timezone.utc)
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda _key: None), QuoteStore())
    rows = [
        {
            "id": 1, "closed_at": now - timedelta(minutes=20),
            "option_tracking": {"instrument_key": "OLD"},
        },
        {
            "id": 2, "closed_at": now + timedelta(seconds=2),
            "option_tracking": {"instrument_key": "FUTURE"},
        },
    ]
    sampler.sync_recently_closed_signals(rows, now=now)
    assert sampler.diagnostics()["tracked_signals"] == 0



def test_postgres_recently_closed_query_is_bounded_by_day_module_and_time():
    store = PostgresStore.__new__(PostgresStore)
    calls = []

    def fake_run(sql, params, mode):
        calls.append((sql, params, mode))
        return []

    store._run = fake_run
    day = date(2026, 12, 7)
    since = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)

    assert store.recently_closed_signals(day, module="A", since=since) == []
    assert len(calls) == 1
    sql, params, mode = calls[0]
    assert "trade_day=%s" in sql
    assert "status NOT IN ('OPEN','TP1')" in sql
    assert "closed_at >= %s" in sql
    assert "closed_at <= %s" in sql
    assert "option_tracking IS NOT NULL" in sql
    assert "module=%s" in sql
    assert params[0] == day
    assert params[1] == since
    assert params[-1] == "A"
    assert mode == "all"
