from datetime import timedelta
from types import SimpleNamespace

import pandas as pd

import app.replay as replay
from app.common import SymbolInfo


class OneShotStrategy:
    def __init__(self):
        self.calls = 0

    def evaluate(self, info, frame, features, ctx):
        self.calls += 1
        if self.calls == 1:
            return SimpleNamespace(side="LONG", atr=1.0), None
        return None, "no_signal"


def fixture_frame():
    index = pd.date_range(
        "2026-12-01 09:15", periods=47, freq="5min", tz="Asia/Kolkata"
    )
    frame = pd.DataFrame({
        "open": [100.0] * len(index),
        "high": [101.0] * len(index),
        "low": [99.0] * len(index),
        "close": [100.0] * len(index),
        "volume": [1000.0] * len(index),
    }, index=index)
    # First entry bar: open differs from the signal-bar close and both barriers
    # are touched, so the replay must enter at this open and resolve stop-first.
    frame.iloc[45, frame.columns.get_loc("open")] = 100.5
    frame.iloc[45, frame.columns.get_loc("high")] = 103.0
    frame.iloc[45, frame.columns.get_loc("low")] = 98.0
    frame.iloc[45, frame.columns.get_loc("close")] = 101.0
    return frame


def patch_replay(monkeypatch, strategy):
    monkeypatch.setattr(replay, "_add_replay_features", lambda frame: frame.copy())
    monkeypatch.setattr(
        replay, "_features_at",
        lambda history, pos, candle_minutes: SimpleNamespace(
            atr=1.0, bar_end=history.index[pos] + pd.Timedelta(minutes=candle_minutes)
        ),
    )
    monkeypatch.setitem(replay.REPLAY_ENGINES, "A", strategy)


def test_replay_enters_next_bar_open_and_stop_wins_same_bar_collision(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trades = replay.replay_symbol(info, fixture_frame(), engine_ids=["A"])

    assert len(trades) == 1
    trade = trades[0]
    assert trade["entry"] == 100.5
    assert trade["exit_reason"] == "SL"
    assert trade["gross_r"] == -1.0
    assert trade["bars_held"] == 1


def test_replay_does_not_enter_across_overnight_gap(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    frame = fixture_frame()
    shifted = frame.copy()
    shifted.index = list(frame.index[:45]) + list(pd.date_range(
        "2026-12-02 09:15", periods=2, freq="5min", tz="Asia/Kolkata"
    ))
    # Signal is emitted on the final bar of day one; the next bar is day two.
    frame = shifted.iloc[:45].copy()
    frame = pd.concat([frame, shifted.iloc[45:]])
    trades = replay.replay_symbol(info, frame, engine_ids=["A"])
    assert trades == []


def test_replay_summary_reports_per_engine_expectancy_and_drawdown():
    trades = [
        {"engine": "A", "symbol": "X", "signal_bar_ts": "2026-12-01T09:15:00+05:30", "gross_r": 1.5},
        {"engine": "A", "symbol": "Y", "signal_bar_ts": "2026-12-01T09:20:00+05:30", "gross_r": -1.0},
        {"engine": "D", "symbol": "Z", "signal_bar_ts": "2026-12-01T09:25:00+05:30", "gross_r": 0.5},
    ]
    report = replay.summarize_replay(trades)
    assert report["A"]["trades"] == 2
    assert report["A"]["win_rate_pct"] == 50.0
    assert report["A"]["expectancy_r"] == 0.25
    assert report["A"]["max_drawdown_r"] == 1.0
    assert report["D"]["net_r"] == 0.5


def test_replay_rejects_naive_timestamps():
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    frame = fixture_frame()
    frame.index = frame.index.tz_localize(None)
    try:
        replay.replay_symbol(info, frame, engine_ids=["A"])
    except ValueError as exc:
        assert "timezone-aware" in str(exc)
    else:
        raise AssertionError("naive timestamps must be rejected")


class AlwaysStrategy:
    def evaluate(self, info, frame, features, ctx):
        return SimpleNamespace(side="LONG", atr=1.0), None


def test_replay_mirrors_g_and_morning_one_signal_per_symbol_per_day(monkeypatch):
    monkeypatch.setattr(replay, "_add_replay_features", lambda frame: frame.copy())
    monkeypatch.setattr(
        replay, "_features_at",
        lambda history, pos, candle_minutes: SimpleNamespace(
            atr=1.0, bar_end=history.index[pos] + pd.Timedelta(minutes=candle_minutes)
        ),
    )
    monkeypatch.setitem(replay.REPLAY_ENGINES, "G", AlwaysStrategy())
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "G", tick=0.05)
    day_one = pd.date_range(
        "2026-12-01 09:15", periods=75, freq="5min", tz="Asia/Kolkata"
    )
    day_two = pd.date_range(
        "2026-12-02 09:15", periods=46, freq="5min", tz="Asia/Kolkata"
    )
    index = day_one.append(day_two)
    frame = pd.DataFrame({
        "open": [100.0] * len(index), "high": [101.0] * len(index),
        "low": [99.0] * len(index), "close": [100.0] * len(index),
        "volume": [1000.0] * len(index),
    }, index=index)

    trades = replay.replay_symbol(info, frame, engine_ids=["G"])

    assert len(trades) == 2
    assert {pd.Timestamp(row["signal_bar_ts"]).date() for row in trades} == {
        day_one[-1].date(), day_two[-1].date()
    }


def test_morning_native_replay_uses_2_5_atr_stop_without_fixed_target(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    monkeypatch.setitem(replay.REPLAY_ENGINES, "MORNING_V1", strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "G", tick=0.05)
    frame = fixture_frame()
    frame.iloc[45, frame.columns.get_loc("low")] = 97.0

    trades = replay.replay_symbol(
        info, frame, engine_ids=["MORNING_V1"],
        config=replay.ReplayConfig(morning_native=True),
    )

    assert len(trades) == 1
    trade = trades[0]
    assert trade["stop"] == 98.0
    assert trade["target"] is None
    assert trade["exit_reason"] == "SL"
    assert trade["gross_r"] == -1.0


def test_morning_native_replay_holds_until_session_close_without_stop(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    monkeypatch.setitem(replay.REPLAY_ENGINES, "MORNING_V1", strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "G", tick=0.05)
    index = pd.date_range(
        "2026-12-01 09:15", periods=75, freq="5min", tz="Asia/Kolkata"
    )
    frame = pd.DataFrame({
        "open": [100.0] * 75, "high": [101.0] * 75,
        "low": [99.0] * 75, "close": [100.0] * 75,
        "volume": [1000.0] * 75,
    }, index=index)

    trades = replay.replay_symbol(
        info, frame, engine_ids=["MORNING_V1"],
        config=replay.ReplayConfig(morning_native=True),
    )

    assert len(trades) == 1
    assert trades[0]["exit_reason"] == "EOD"
    assert trades[0]["bars_held"] == 30


def test_replay_mirrors_live_scanner_entry_time_window(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    index = pd.date_range(
        "2026-12-01 14:00", periods=47, freq="5min", tz="Asia/Kolkata"
    )
    frame = pd.DataFrame({
        "open": [100.0] * 47, "high": [101.0] * 47,
        "low": [99.0] * 47, "close": [100.0] * 47,
        "volume": [1000.0] * 47,
    }, index=index)

    trades = replay.replay_symbol(info, frame, engine_ids=["A"])

    assert trades == []
    assert strategy.calls == 0


def test_combined_morning_native_variant_reuses_one_signal_evaluation(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    monkeypatch.setitem(replay.REPLAY_ENGINES, "MORNING_V1", strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "G", tick=0.05)
    frame = fixture_frame()
    frame.iloc[45, frame.columns.get_loc("low")] = 98.5

    trades = replay.replay_symbol(
        info, frame, engine_ids=["MORNING_V1"], include_morning_native=True,
    )

    assert {trade["engine"] for trade in trades} == {
        "MORNING_V1", "MORNING_V1_NATIVE"
    }
    by_engine = {trade["engine"]: trade for trade in trades}
    assert by_engine["MORNING_V1"]["exit_reason"] == "SL"
    assert by_engine["MORNING_V1_NATIVE"]["target"] is None
    assert by_engine["MORNING_V1_NATIVE"]["stop"] == 98.0
    assert by_engine["MORNING_V1_NATIVE"]["exit_reason"] == "TIME"
