from datetime import timedelta

import pandas as pd
import pytest

from app.common import SymbolInfo
from app.indicators import Features
from app.signal_engines.engine_a_v2 import (
    EngineAV2Config, SideConfig, build_next_open_signal, evaluate_setup,
)


def case(side=1, volume=1800.0):
    idx = pd.date_range("2026-11-03 10:00", periods=25, freq="5min", tz="Asia/Kolkata")
    close = 100.2 if side > 0 else 99.8
    ema9, ema21 = (100.1, 100.0) if side > 0 else (99.9, 100.0)
    vwap = 99.8 if side > 0 else 100.2
    op = 100.0 if side > 0 else 100.0
    high, low = (100.5, 99.9) if side > 0 else (100.2, 99.5)
    frame = pd.DataFrame({
        "open": [100.0] * 24 + [op],
        "high": [100.2] * 24 + [high],
        "low": [99.8] * 24 + [low],
        "close": [100.0] * 24 + [close],
        "volume": [1000.0] * 24 + [volume],
        "ema21": [100.0] * 25,
    }, index=idx)
    f = Features(
        bar_ts=idx[-1], bar_end=idx[-1] + timedelta(minutes=5),
        open=op, high=high, low=low, close=close, volume=volume,
        ema9=ema9, ema21=ema21, ema21_slope=0.1 * side, vwap=vwap,
        rsi=56.0 if side > 0 else 49.0, rsi_prev=50.0,
        adx=26.0 if side > 0 else 31.0, adx_prev2=25.0, adx_max10=32.0,
        pdi=25.0 if side > 0 else 15.0, mdi=15.0 if side > 0 else 25.0,
        atr=1.0, atr_pct=1.0, rvol=1.8, crosses20=0, cross_age=None,
        body_frac=0.5, close_pos=0.7 if side > 0 else 0.3,
        range_atr=0.6,
    )
    return frame, f, SymbolInfo("TEST", "NSE_EQ|TEST", "A", tick=0.05)


def test_v2_call_pullback_setup_and_next_open_signal():
    frame, features, info = case(1)
    setup, reason, checks = evaluate_setup(frame, features)
    assert reason is None and setup is not None
    assert setup.side == "LONG"
    assert all(checks[name] for name in (
        "ema_trend", "vwap", "rsi", "adx", "di", "rvol", "pullback_recovery"
    ))
    signal = build_next_open_signal(info, setup, 100.25)
    assert signal is not None
    assert signal.entry == 100.25
    assert signal.sl < signal.entry < signal.tp1 < signal.tp2
    assert signal.indicator_snapshot["entry_mode"] == "NEXT_5M_BAR_OPEN"


def test_v2_put_pullback_setup_and_swing_stop():
    frame, features, info = case(-1, volume=1300.0)
    setup, reason, _ = evaluate_setup(frame, features)
    assert reason is None and setup is not None
    assert setup.side == "SHORT"
    signal = build_next_open_signal(info, setup, 99.75)
    assert signal is not None
    assert signal.sl > signal.entry > signal.tp1 > signal.tp2


@pytest.mark.parametrize("side,field,value,expected", [
    (1, "rsi", 54.99, "rsi"),
    (1, "adx", 24.99, "adx"),
    (1, "pdi", 15.0, "di"),
    (-1, "rsi", 50.01, "rsi"),
    (-1, "adx", 29.99, "adx"),
    (-1, "mdi", 15.0, "di"),
])
def test_v2_independent_directional_thresholds(side, field, value, expected):
    frame, features, _ = case(side)
    setattr(features, field, value)
    setup, reason, checks = evaluate_setup(frame, features)
    assert setup is None
    assert expected in reason
    assert checks[expected] is False


def test_v2_rvol20_is_mandatory_and_direction_specific():
    frame, features, _ = case(1, volume=1200.0)
    setup, reason, checks = evaluate_setup(frame, features)
    assert setup is None
    assert "rvol" in reason
    assert checks["rvol"] is False

    frame, features, _ = case(-1, volume=1100.0)
    setup, reason, checks = evaluate_setup(frame, features)
    assert setup is None
    assert "rvol" in reason
    assert checks["rvol"] is False


def test_v2_vwap_extension_and_pullback_are_checked():
    frame, features, _ = case(1)
    features.vwap = 98.0
    setup, reason, checks = evaluate_setup(frame, features)
    assert setup is None
    assert "vwap_extension" in reason
    assert checks["vwap_extension"] is False

    frame, features, _ = case(1)
    frame.loc[frame.index[-1], "low"] = 100.5
    features.low = 100.5
    setup, reason, checks = evaluate_setup(frame, features)
    assert setup is None
    assert "pullback_recovery" in reason
    assert checks["pullback_recovery"] is False


def test_v2_signal_rejects_stop_outside_configured_atr_bounds():
    frame, features, info = case(1)
    setup, reason, _ = evaluate_setup(frame, features)
    assert reason is None and setup is not None
    config = EngineAV2Config(call_fixed_stop_atr=3.0)
    assert build_next_open_signal(info, setup, 100.25, config=config) is None


def test_v2_score_threshold_cannot_bypass_mandatory_conditions():
    frame, features, _ = case(1)
    features.pdi = features.mdi
    config = EngineAV2Config(score_threshold=0)
    setup, reason, checks = evaluate_setup(frame, features, config)
    assert setup is None
    assert "di" in reason
    assert checks["di"] is False


def test_v2_rejects_explicitly_incomplete_latest_candle():
    frame, features, _ = case(1)
    frame["complete"] = True
    frame.iloc[-1, frame.columns.get_loc("complete")] = False
    setup, reason, _ = evaluate_setup(frame, features)
    assert setup is None
    assert reason == "incomplete_signal_candle"
