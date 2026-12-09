from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd

import app.engine as engine_module
from app.config import IST
from app.engine import Engine, SymbolState


def _frame(stamp):
    return pd.DataFrame(
        {"open": [100.0], "high": [101.0], "low": [99.0],
         "close": [100.5], "volume": [1000]},
        index=pd.DatetimeIndex([stamp]),
    )


class _IntradayClient:
    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = 0

    def intraday(self, key, interval):
        self.calls += 1
        return self.frames.pop(0)


def _engine(client):
    engine = Engine.__new__(Engine)
    engine.client = client
    return engine


def test_stale_intraday_snapshot_is_retried_until_expected_completed_bar(monkeypatch):
    expected = datetime(2026, 12, 9, 10, 50, tzinfo=IST)
    now = expected + timedelta(minutes=5)
    history_index = pd.date_range(
        end=expected - timedelta(minutes=5), periods=45, freq="5min",
    )
    history = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.0,
         "close": 100.5, "volume": 1000},
        index=history_index,
    )
    client = _IntradayClient([
        _frame(expected - timedelta(minutes=5)),
        _frame(expected),
    ])
    monkeypatch.setattr(engine_module._time, "sleep", lambda _seconds: None)
    state = SymbolState(
        info=SimpleNamespace(key="NSE_FO|TEST", symbol="NIFTYFPI"),
        hist=history,
        warm_day=now.date(),
    )

    result = _engine(client)._load_one(state, now, expected)

    assert client.calls == 2
    assert result.index[-1] == expected
    assert state.err == ""


def test_current_intraday_snapshot_is_not_retried(monkeypatch):
    expected = datetime(2026, 12, 9, 10, 50, tzinfo=IST)
    now = expected + timedelta(minutes=5)
    client = _IntradayClient([_frame(expected)])
    monkeypatch.setattr(engine_module._time, "sleep", lambda _seconds: None)
    state = SymbolState(
        info=SimpleNamespace(key="NSE_FO|TEST", symbol="NIFTYFPI"),
        hist=pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
        warm_day=now.date(),
    )

    result = _engine(client)._load_one(state, now, expected)

    assert client.calls == 1
    assert result.index[-1] == expected


def test_stale_intraday_data_remains_stale_after_retry(monkeypatch):
    expected = datetime(2026, 12, 9, 10, 50, tzinfo=IST)
    now = expected + timedelta(minutes=5)
    client = _IntradayClient([
        _frame(expected - timedelta(minutes=5)),
        _frame(expected - timedelta(minutes=5)),
    ])
    monkeypatch.setattr(engine_module._time, "sleep", lambda _seconds: None)
    state = SymbolState(
        info=SimpleNamespace(key="NSE_FO|TEST", symbol="NIFTYFPI"),
        hist=pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
        warm_day=now.date(),
    )

    result = _engine(client)._load_one(state, now, expected)

    assert client.calls == 2
    assert result.index[-1] == expected - timedelta(minutes=5)
    assert state.err.startswith("intraday_stale_after_retry")


class _FallbackClient(_IntradayClient):
    def __init__(self, frames, historical_frame):
        super().__init__(frames)
        self.historical_frame = historical_frame
        self.historical_args = None

    def historical(self, key, from_date, to_date, interval):
        self.historical_args = (key, from_date, to_date, interval)
        return self.historical_frame


def test_same_day_historical_fallback_recovers_exact_expected_bar(monkeypatch):
    expected = datetime(2026, 12, 9, 10, 50, tzinfo=IST)
    now = expected + timedelta(minutes=5)
    history_index = pd.date_range(
        end=expected - timedelta(minutes=5), periods=45, freq="5min",
    )
    history = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.0,
         "close": 100.5, "volume": 1000},
        index=history_index,
    )
    stale = _frame(expected - timedelta(minutes=5))
    client = _FallbackClient([stale, stale], _frame(expected))
    monkeypatch.setattr(engine_module._time, "sleep", lambda _seconds: None)
    state = SymbolState(
        info=SimpleNamespace(key="NSE_FO|TEST", symbol="NIFTYFPI"),
        hist=history,
        warm_day=now.date(),
    )

    result = _engine(client)._load_one(state, now, expected)

    assert client.calls == 2
    assert client.historical_args == (
        "NSE_FO|TEST", now.date() - timedelta(days=1), now.date(), 5,
    )
    assert result.index[-1] == expected
    assert state.err == ""


def test_stale_same_day_historical_fallback_does_not_relax_freshness(monkeypatch):
    expected = datetime(2026, 12, 9, 10, 50, tzinfo=IST)
    now = expected + timedelta(minutes=5)
    stale = _frame(expected - timedelta(minutes=5))
    client = _FallbackClient([stale, stale], stale)
    monkeypatch.setattr(engine_module._time, "sleep", lambda _seconds: None)
    state = SymbolState(
        info=SimpleNamespace(key="NSE_FO|TEST", symbol="NIFTYFPI"),
        hist=pd.DataFrame(columns=["open", "high", "low", "close", "volume"]),
        warm_day=now.date(),
    )

    result = _engine(client)._load_one(state, now, expected)

    assert result.index[-1] == expected - timedelta(minutes=5)
    assert "historical_today_fallback_stale" in state.err
