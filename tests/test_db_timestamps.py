from datetime import datetime, timezone

from app.db import _as_utc_datetime


def test_normalizes_unix_seconds_to_aware_utc_datetime():
    result = _as_utc_datetime(1796800000)
    assert result.tzinfo is timezone.utc
    assert result.timestamp() == 1796800000


def test_normalizes_unix_milliseconds_to_aware_utc_datetime():
    result = _as_utc_datetime(1796800000000)
    assert result.tzinfo is timezone.utc
    assert result.timestamp() == 1796800000


def test_normalizes_iso_z_and_naive_datetimes_to_utc():
    assert _as_utc_datetime("2026-12-09T04:00:00Z") == datetime(2026, 12, 9, 4, tzinfo=timezone.utc)
    assert _as_utc_datetime(datetime(2026, 12, 9, 4)) == datetime(2026, 12, 9, 4, tzinfo=timezone.utc)


def test_converts_aware_datetime_to_utc():
    value = datetime.fromisoformat("2026-12-09T09:30:00+05:30")
    assert _as_utc_datetime(value) == datetime(2026, 12, 9, 4, tzinfo=timezone.utc)


def test_preserves_null_timestamp():
    assert _as_utc_datetime(None) is None
    assert _as_utc_datetime("") is None


def test_postgres_quote_insert_binds_all_timestamp_columns_as_utc(monkeypatch):
    from app.db import PostgresStore

    store = object.__new__(PostgresStore)
    captured = {}
    def fake_run(sql, params, mode):
        captured["params"] = params
        return (1,)
    monkeypatch.setattr(store, "_run", fake_run)
    store.add_option_quote_observations([{
        "signal_id": 7,
        "instrument_key": "NSE_FO|TEST",
        "quote_timestamp": "2026-12-09T04:00:00Z",
        "quote_received_at": 1796800000000,
        "exchange_trade_timestamp": 1796800000,
        "book_received_at": "2026-12-09T09:30:00+05:30",
    }])
    params = captured["params"]
    assert params[8] == datetime(2026, 12, 9, 4, tzinfo=timezone.utc)
    assert params[9] == datetime.fromtimestamp(1796800000, tz=timezone.utc)
    assert params[10] == datetime.fromtimestamp(1796800000, tz=timezone.utc)
    assert params[11] == datetime(2026, 12, 9, 4, tzinfo=timezone.utc)

def test_postgres_quote_insert_prefers_explicit_receipt_timestamp(monkeypatch):
    from app.db import PostgresStore

    store = object.__new__(PostgresStore)
    captured = {}

    def fake_run(sql, params, mode):
        captured["params"] = params
        return (1,)

    monkeypatch.setattr(store, "_run", fake_run)
    store.add_option_quote_observations([{
        "signal_id": 7,
        "instrument_key": "NSE_FO|TEST",
        "quote_timestamp": "2026-12-09T04:00:00Z",
        "quote_received_at": "2026-12-09T04:00:02Z",
        "exchange_trade_timestamp": "2026-12-09T03:59:59Z",
    }])
    params = captured["params"]
    assert params[8] == datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)
    assert params[9] == datetime(2026, 12, 9, 4, 0, 2, tzinfo=timezone.utc)
    assert params[10] == datetime(2026, 12, 9, 3, 59, 59, tzinfo=timezone.utc)
