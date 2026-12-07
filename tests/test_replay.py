from types import SimpleNamespace
from datetime import time

import pandas as pd
import numpy as np

import app.replay as replay
from app.signal_engines import ema_cross
from app.common import SymbolInfo
from app.tracker import LIVE_SESSION_END, simulate_with_exit_time


class OneShotStrategy:
    def __init__(self):
        self.calls = 0

    def evaluate(self, info, frame, features, ctx):
        self.calls += 1
        if self.calls == 1:
            return SimpleNamespace(side="LONG", atr=1.0), None
        return None, "no_signal"


def fixture_frame():
    index = pd.date_range("2026-12-01 09:15", periods=47, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({
        "open":[100.0]*47,"high":[101.0]*47,"low":[99.0]*47,
        "close":[100.0]*47,"volume":[1000.0]*47,
    }, index=index)
    frame.iloc[45, frame.columns.get_loc("open")] = 100.5
    frame.iloc[45, frame.columns.get_loc("high")] = 103.0
    frame.iloc[45, frame.columns.get_loc("low")] = 98.0
    frame.iloc[45, frame.columns.get_loc("close")] = 101.0
    return frame


def patch_replay(monkeypatch, strategy):
    monkeypatch.setattr(replay, "_add_replay_features", lambda frame: frame.copy())
    monkeypatch.setattr(replay, "_features_at", lambda history, pos, candle_minutes:
        SimpleNamespace(atr=1.0, bar_end=history.index[pos]+pd.Timedelta(minutes=candle_minutes)))
    monkeypatch.setitem(replay.REPLAY_ENGINES, "A", strategy)


def test_replay_next_bar_open_and_stop_first(monkeypatch):
    strategy = OneShotStrategy()
    patch_replay(monkeypatch, strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    trades = replay.replay_symbol(info, fixture_frame(), engine_ids=["A"])
    assert len(trades) == 1
    assert trades[0]["entry"] == 100.5
    assert trades[0]["exit_reason"] == "SL"
    assert trades[0]["gross_r"] == -1.0


def test_replay_rejects_naive_timestamps():
    frame = fixture_frame()
    frame.index = frame.index.tz_localize(None)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    try:
        replay.replay_symbol(info, frame, engine_ids=["A"])
    except ValueError as exc:
        assert "timezone-aware" in str(exc)
    else:
        raise AssertionError("naive timestamps must be rejected")


def test_replay_registry_contains_only_retained_engines():
    assert set(replay.REPLAY_ENGINES) == {"A", "HYBRID"}


def test_replay_summary_reports_expectancy_and_drawdown():
    rows = [
        {"engine":"A","symbol":"X","side":"LONG","signal_bar_ts":"2026-12-01T09:15:00+05:30","gross_r":1.5},
        {"engine":"A","symbol":"Y","side":"SHORT","signal_bar_ts":"2026-12-01T09:20:00+05:30","gross_r":-1.0},
        {"engine":"HYBRID","symbol":"Z","side":"LONG","signal_bar_ts":"2026-12-01T09:25:00+05:30","gross_r":0.5},
    ]
    report = replay.summarize_replay(rows)
    assert report["A"]["expectancy_r"] == 0.25
    assert report["A"]["max_drawdown_r"] == 1.0
    assert report["A"]["by_side"]["LONG"]["net_r"] == 1.5
    assert report["A"]["by_side"]["SHORT"]["net_r"] == -1.0
    assert report["A"]["by_side"]["SHORT"]["expectancy_r"] == -1.0
    assert report["HYBRID"]["net_r"] == 0.5



class RepeatedSignalStrategy:
    def __init__(self):
        self.calls = 0

    def evaluate(self, info, frame, features, ctx):
        self.calls += 1
        return SimpleNamespace(
            side="LONG", atr=1.0, entry=100.0, sl=99.0,
            tp1=101.5, tp2=102.0,
        ), None


def test_replay_uses_live_signal_levels_not_next_open(monkeypatch):
    strategy = OneShotStrategy()
    # These are the same close-based levels produced by Engine A.
    def evaluate(info, frame, features, ctx):
        if strategy.calls:
            return None, "no_signal"
        strategy.calls += 1
        return SimpleNamespace(
            side="LONG", atr=1.0, entry=100.0, sl=99.0,
            tp1=101.5, tp2=102.0,
        ), None

    strategy.evaluate = evaluate
    patch_replay(monkeypatch, strategy)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    trades = replay.replay_symbol(info, fixture_frame(), engine_ids=["A"])
    assert len(trades) == 1
    # Next candle opens at 100.50, but live signal/tracker levels use 100.00.
    assert trades[0]["entry"] == 100.0
    assert trades[0]["stop"] == 99.0
    assert trades[0]["exit_reason"] == "SL"
    assert trades[0]["gross_r"] == -1.0


def test_engine_a_replay_does_not_overlap_same_symbol_trades(monkeypatch):
    strategy = RepeatedSignalStrategy()
    patch_replay(monkeypatch, strategy)
    index = pd.date_range("2026-12-01 09:15", periods=60, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({
        "open":[100.0]*60, "high":[100.5]*60,
        "low":[99.5]*60, "close":[100.0]*60, "volume":[1000.0]*60,
    }, index=index)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    trades = replay.replay_symbol(
        info, frame, engine_ids=["A"],
        config=replay.ReplayConfig(max_bars=2),
    )
    # No stop/target/EOD occurs in this shortened fixture. The first A
    # signal therefore remains open and blocks all later same-session alerts.
    assert trades == []
    assert strategy.calls == 1



def test_engine_a_directional_adx_quality_bands():
    assert not ema_cross._directional_adx_profile_ok(1, 39.99)
    assert ema_cross._directional_adx_profile_ok(1, 40.0)
    assert ema_cross._directional_adx_profile_ok(1, 55.0)
    assert not ema_cross._directional_adx_profile_ok(-1, 29.99)
    assert ema_cross._directional_adx_profile_ok(-1, 30.0)
    assert ema_cross._directional_adx_profile_ok(-1, 34.99)
    assert not ema_cross._directional_adx_profile_ok(-1, 35.0)



def test_candidate_positions_match_causal_prefilter_and_respect_sessions():
    dates = np.array(["2026-12-01"] * 100, dtype=object)
    dates[51:] = "2026-12-02"
    signs = np.zeros(100)
    signs[50:] = 1
    signs[75:] = -1
    context = (dates, signs)
    expected = [
        pos for pos in range(44, 99)
        if replay._candidate_engines(pos, context)
    ]
    actual = replay._candidate_positions(context, 100).tolist()
    assert actual == expected



def test_engine_a_does_not_force_exit_after_replay_max_bars(monkeypatch):
    class DelayedTarget:
        def __init__(self):
            self.calls = 0

        def evaluate(self, info, frame, features, ctx):
            self.calls += 1
            if self.calls > 1:
                return None, "no_signal"
            return SimpleNamespace(
                side="LONG", atr=1.0, entry=100.0, sl=99.0,
                tp1=101.5, tp2=102.0,
            ), None

    strategy = DelayedTarget()
    patch_replay(monkeypatch, strategy)
    index = pd.date_range("2026-12-01 09:15", periods=60, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({
        "open":[100.0]*60, "high":[100.5]*60,
        "low":[99.5]*60, "close":[100.0]*60, "volume":[1000.0]*60,
    }, index=index)
    # TP1 and TP2 are touched only well after max_bars=2.
    frame.iloc[55, frame.columns.get_loc("high")] = 102.5
    frame.iloc[55, frame.columns.get_loc("low")] = 100.1
    frame.iloc[55, frame.columns.get_loc("open")] = 100.2
    frame.iloc[55, frame.columns.get_loc("close")] = 100.2
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    trades = replay.replay_symbol(
        info, frame, engine_ids=["A"], config=replay.ReplayConfig(max_bars=2),
    )
    assert len(trades) == 1
    assert trades[0]["exit_reason"] == "TP2"
    assert trades[0]["bars_held"] > 2
    assert trades[0]["gross_r"] == 1.75



def test_engine_a_replay_uses_live_1515_session_end():
    index = pd.date_range("2026-12-01 09:15", periods=75, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({
        "open":[100.0]*75, "high":[100.5]*75,
        "low":[99.5]*75, "close":[100.0]*75, "volume":[1000.0]*75,
    }, index=index)
    signal = SimpleNamespace(
        side="LONG", atr=1.0, entry=100.0, sl=99.0,
        tp1=101.5, tp2=102.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    trade = replay._simulate_one(
        signal, frame, 68, info, "A", replay.ReplayConfig(max_bars=2),
    )
    assert trade is not None
    assert trade["exit_reason"] == "EOD"
    assert trade["exit_bar_ts"] == index[71].isoformat()



def test_hybrid_replay_does_not_force_exit_after_max_bars():
    index = pd.date_range("2026-12-01 09:15", periods=60, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({
        "open": [100.0] * 60, "high": [100.5] * 60,
        "low": [99.5] * 60, "close": [100.0] * 60, "volume": [1000.0] * 60,
    }, index=index)
    # The second target is reached far beyond max_bars=2.
    frame.iloc[55, frame.columns.get_loc("high")] = 102.5
    frame.iloc[55, frame.columns.get_loc("low")] = 100.1
    frame.iloc[55, frame.columns.get_loc("open")] = 100.2
    frame.iloc[55, frame.columns.get_loc("close")] = 100.2
    signal = SimpleNamespace(
        side="LONG", atr=1.0, entry=100.0, sl=99.0, tp1=101.5, tp2=102.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trade = replay._simulate_one(
        signal, frame, 0, info, "HYBRID",
        replay.ReplayConfig(max_bars=2, session_end=time(15, 30)),
    )

    assert trade is not None
    assert trade["exit_reason"] == "TP2"
    assert trade["bars_held"] > 2
    assert trade["gross_r"] == 1.75


def test_hybrid_replay_uses_same_1515_cutoff_and_confirmation_time_as_live_tracker():
    index = pd.date_range("2026-12-01 09:15", periods=75, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({
        "open": [100.0] * 75, "high": [100.5] * 75,
        "low": [99.5] * 75, "close": [100.0] * 75, "volume": [1000.0] * 75,
    }, index=index)
    signal = SimpleNamespace(
        side="LONG", atr=1.0, entry=100.0, sl=99.0, tp1=101.5, tp2=102.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)
    config = replay.ReplayConfig(max_bars=2, session_end=time(15, 30))

    trade = replay._simulate_one(signal, frame, 68, info, "HYBRID", config)
    row = {
        "side": "LONG", "entry": 100.0, "sl": 99.0,
        "tp1": 101.5, "tp2": 102.0, "bar_ts": index[68],
    }
    live_status, live_r, live_exit_at = simulate_with_exit_time(
        row, frame, LIVE_SESSION_END, candle_min=config.candle_minutes,
    )

    assert trade is not None
    assert trade["exit_reason"] == "EOD"
    assert trade["exit_bar_ts"] == index[71].isoformat()
    assert trade["exit_confirmation_ts"] == index[72].isoformat()
    assert live_status == "EOD"
    assert trade["gross_r"] == live_r
    assert pd.Timestamp(trade["exit_confirmation_ts"]) == pd.Timestamp(live_exit_at)



def test_replay_prices_gap_through_initial_stop_at_open():
    index = pd.date_range("2026-12-01 09:15", periods=3, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame([
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "volume": 1000.0},
        {"open": 97.0, "high": 100.0, "low": 96.0, "close": 98.0, "volume": 1000.0},
        {"open": 98.0, "high": 99.0, "low": 97.5, "close": 98.5, "volume": 1000.0},
    ], index=index)
    signal = SimpleNamespace(
        side="LONG", atr=1.0, entry=100.0, sl=99.0, tp1=101.0, tp2=102.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trade = replay._simulate_one(signal, frame, 0, info, "A", replay.ReplayConfig())
    assert trade is not None
    assert trade["exit_reason"] == "SL"
    assert trade["exit"] == 97.0
    assert trade["gross_r"] == -3.0
    assert trade["gross_points"] == -3.0


def test_replay_prices_gap_through_breakeven_after_tp1_at_open():
    index = pd.date_range("2026-12-01 09:15", periods=3, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame([
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "volume": 1000.0},
        {"open": 100.0, "high": 101.2, "low": 100.2, "close": 100.8, "volume": 1000.0},
        {"open": 98.0, "high": 100.0, "low": 97.0, "close": 99.0, "volume": 1000.0},
    ], index=index)
    signal = SimpleNamespace(
        side="LONG", atr=1.0, entry=100.0, sl=99.0, tp1=101.0, tp2=102.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trade = replay._simulate_one(signal, frame, 0, info, "A", replay.ReplayConfig())
    assert trade is not None
    assert trade["exit_reason"] == "TP1_BE"
    assert trade["exit"] == 98.0
    assert trade["gross_r"] == -0.5
    assert trade["gross_points"] == -0.5



def test_replay_prices_gap_through_short_initial_stop_at_open():
    index = pd.date_range("2026-12-01 09:15", periods=3, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame([
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "volume": 1000.0},
        {"open": 103.0, "high": 104.0, "low": 99.5, "close": 102.0, "volume": 1000.0},
        {"open": 102.0, "high": 103.0, "low": 101.5, "close": 102.5, "volume": 1000.0},
    ], index=index)
    signal = SimpleNamespace(
        side="SHORT", atr=1.0, entry=100.0, sl=101.0, tp1=99.0, tp2=98.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trade = replay._simulate_one(signal, frame, 0, info, "A", replay.ReplayConfig())
    assert trade is not None
    assert trade["exit_reason"] == "SL"
    assert trade["exit"] == 103.0
    assert trade["gross_r"] == -3.0


def test_replay_prices_gap_through_short_breakeven_after_tp1_at_open():
    index = pd.date_range("2026-12-01 09:15", periods=4, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame([
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "volume": 1000.0},
        {"open": 100.0, "high": 99.8, "low": 98.8, "close": 99.2, "volume": 1000.0},
        {"open": 102.0, "high": 103.0, "low": 99.5, "close": 102.0, "volume": 1000.0},
        {"open": 102.0, "high": 102.5, "low": 101.5, "close": 102.0, "volume": 1000.0},
    ], index=index)
    signal = SimpleNamespace(
        side="SHORT", atr=1.0, entry=100.0, sl=101.0, tp1=99.0, tp2=98.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trade = replay._simulate_one(signal, frame, 0, info, "A", replay.ReplayConfig())
    assert trade is not None
    assert trade["exit_reason"] == "TP1_BE"
    assert trade["exit"] == 102.0
    assert trade["gross_r"] == -0.5


def test_replay_same_bar_tp1_breakeven_collision_uses_entry():
    index = pd.date_range("2026-12-01 09:15", periods=3, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame([
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "volume": 1000.0},
        {"open": 99.5, "high": 101.2, "low": 99.4, "close": 100.2, "volume": 1000.0},
        {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "volume": 1000.0},
    ], index=index)
    signal = SimpleNamespace(
        side="LONG", atr=1.0, entry=100.0, sl=99.0, tp1=101.0, tp2=102.0,
    )
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)

    trade = replay._simulate_one(signal, frame, 0, info, "A", replay.ReplayConfig())
    assert trade is not None
    assert trade["exit_reason"] == "TP1_BE"
    assert trade["exit"] == 100.0
    assert trade["gross_r"] == 0.5


def test_candidate_context_rejects_overnight_boundary_cross():
    dates = np.array(["2026-12-01"] * 50 + ["2026-12-02"] * 5, dtype=object)
    signs = np.ones(55)
    signs[50:] = -1
    context = (dates, signs)

    # The first bar of the new session flips sign against the prior close.
    assert not replay._fresh_cross_candidate(50, -1, signs, dates)
    assert 50 not in replay._candidate_positions(context, len(signs))
