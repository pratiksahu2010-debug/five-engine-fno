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
