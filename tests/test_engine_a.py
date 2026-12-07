from datetime import timedelta

import pandas as pd

from app.common import Ctx, SymbolInfo
from app.indicators import Features
from app.signal_engines.ema_cross import evaluate


def make_case(side=1, age=0):
    idx = pd.date_range("2026-11-03 10:00", periods=8, freq="5min", tz="Asia/Kolkata")
    ema9 = [99.0] * 8
    ema21 = [100.0] * 8
    cross_at = len(idx) - 1 - age
    for i in range(cross_at, len(idx)):
        ema9[i], ema21[i] = 101.0, 100.0
    if side < 0:
        for i in range(8):
            ema9[i], ema21[i] = 101.0, 100.0
        for i in range(cross_at, len(idx)):
            ema9[i], ema21[i] = 99.0, 100.0
    df = pd.DataFrame({"ema9": ema9, "ema21": ema21}, index=idx)
    ts = idx[-1]
    f = Features(
        bar_ts=ts, bar_end=ts + timedelta(minutes=5),
        open=100.0, high=102.0, low=99.0, close=101.0 if side > 0 else 99.0,
        volume=1000.0, ema9=ema9[-1], ema21=ema21[-1], ema21_slope=0.2 * side,
        vwap=100.0, rsi=60.0 if side > 0 else 40.0, rsi_prev=50.0,
        adx=40.0 if side > 0 else 32.0, adx_prev2=27.0, adx_max10=42.0,
        pdi=30.0 if side > 0 else 10.0, mdi=10.0 if side > 0 else 30.0,
        atr=1.0, atr_pct=0.99, rvol=1.6 if side > 0 else 0.8, crosses20=1, cross_age=age,
        body_frac=0.6, close_pos=0.8 if side > 0 else 0.2, range_atr=3.0,
    )
    return df, f, SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05)


def test_a_accepts_fresh_bullish_cross():
    df, f, info = make_case(1, 0)
    signal, reason = evaluate(info, df, f, Ctx())
    assert reason is None
    assert signal.module == "A"
    assert signal.side == "LONG"
    assert signal.sl < signal.entry < signal.tp1 < signal.tp2


def test_a_accepts_cross_two_bars_old():
    df, f, info = make_case(1, 2)
    signal, reason = evaluate(info, df, f, Ctx())
    assert reason is None
    assert signal is not None


def test_a_rejects_cross_older_than_three_completed_bars():
    df, f, info = make_case(1, 3)
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "fresh_cross_missing"


def test_a_rejects_wrong_rsi_and_di():
    df, f, info = make_case(1, 0)
    f.rsi = 70.0
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "rsi_direction"



def test_a_rejects_long_when_adx_below_40():
    df, f, info = make_case(1, 0)
    f.adx = 39.99
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "long_adx_min_40"


def test_a_rejects_long_when_close_is_not_in_upper_20_percent():
    df, f, info = make_case(1, 0)
    f.close_pos = 0.79
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "long_close_position"

def test_a_fails_closed_when_directional_indicators_are_missing():
    df, f, info = make_case(1, 0)
    f.mdi = float("nan")
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None and reason == "invalid_confirmation_data"



def test_a_accepts_short_at_lower_adx_band_boundary():
    df, f, info = make_case(-1, 0)
    f.adx = 30.0
    signal, reason = evaluate(info, df, f, Ctx())
    assert reason is None
    assert signal is not None and signal.side == "SHORT"


def test_a_rejects_short_below_directional_adx_band():
    df, f, info = make_case(-1, 0)
    f.adx = 29.99
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "short_adx_band_30_35"


def test_a_short_rsi_band_is_inclusive_and_directional():
    for value in (32.0, 48.0):
        df, f, info = make_case(-1, 0)
        f.rsi = value
        signal, reason = evaluate(info, df, f, Ctx())
        assert reason is None and signal is not None
    for value in (31.99, 48.01):
        df, f, info = make_case(-1, 0)
        f.rsi = value
        signal, reason = evaluate(info, df, f, Ctx())
        assert signal is None and reason == "rsi_direction"


def test_a_short_requires_minus_di_to_lead():
    df, f, info = make_case(-1, 0)
    f.mdi = f.pdi
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "di_direction"


def test_a_rejects_cross_from_previous_session():
    df, f, info = make_case(-1, 1)
    idx = list(pd.date_range(
        "2026-11-02 14:50", periods=8, freq="5min", tz="Asia/Kolkata"
    ))
    idx[-1] = pd.Timestamp("2026-11-03 09:15", tz="Asia/Kolkata")
    df.index = pd.DatetimeIndex(idx)
    # The bearish cross is on the previous session's final bar; the current
    # session bar must not inherit that cross as a fresh setup.
    f.bar_ts = df.index[-1]
    f.bar_end = f.bar_ts + pd.Timedelta(minutes=5)
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "fresh_cross_missing"



def test_a_rejects_short_at_upper_adx_band_boundary():
    df, f, info = make_case(-1, 0)
    f.adx = 35.0
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "short_adx_band_30_35"



def test_a_rejects_short_below_global_adx_floor():
    df, f, info = make_case(-1, 0)
    f.adx = 19.99
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "adx_min"



def test_a_short_rvol_quality_band_boundaries():
    from app.signal_engines.ema_cross import _short_rvol_profile_ok

    assert not _short_rvol_profile_ok(0.4999)
    assert _short_rvol_profile_ok(0.5)
    assert _short_rvol_profile_ok(1.1999)
    assert not _short_rvol_profile_ok(1.2)
    assert not _short_rvol_profile_ok(float("nan"))


def test_a_rejects_short_outside_rvol_quality_band():
    df, f, info = make_case(-1, 0)
    f.rvol = 1.2
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "short_rvol_0_5_to_1_2"


def test_a_rejects_overnight_cross_on_first_bar_of_session():
    df, f, info = make_case(-1, 0)
    idx = list(pd.date_range(
        "2026-11-02 14:45", periods=8, freq="5min", tz="Asia/Kolkata"
    ))
    idx[-1] = pd.Timestamp("2026-11-03 09:15", tz="Asia/Kolkata")
    df.index = pd.DatetimeIndex(idx)
    f.bar_ts = df.index[-1]
    f.bar_end = f.bar_ts + pd.Timedelta(minutes=5)

    # The previous session closed bullish; only the opening candle flips bearish.
    signal, reason = evaluate(info, df, f, Ctx())
    assert signal is None
    assert reason == "fresh_cross_missing"
