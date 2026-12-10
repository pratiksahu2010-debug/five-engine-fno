from datetime import timedelta

import pandas as pd

from app.common import Ctx, SymbolInfo
from app.indicators import Features
from app.signal_engines.hybrid import evaluate


def case(side=1):
    idx = pd.date_range("2026-11-03 11:00", periods=8, freq="5min", tz="Asia/Kolkata")
    ema9 = [99.0] * 8
    ema21 = [100.0] * 8
    if side > 0:
        ema9[-1] = 100.02
        ema21[-1] = 100.0
        close, vwap, rsi, pdi, mdi, rvol = 100.1, 100.0, 58.0, 30.0, 10.0, 1.2
    else:
        ema9 = [101.0] * 8
        ema9[-1] = 99.98
        ema21[-1] = 100.0
        close, vwap, rsi, pdi, mdi, rvol = 99.5, 100.0, 42.0, 10.0, 30.0, 0.5
    # Create a fresh cross on the current bar.
    df = pd.DataFrame({"ema9": ema9, "ema21": ema21}, index=idx)
    ts = idx[-1]
    f = Features(ts, ts + timedelta(minutes=5), close, close + 0.2, close - 0.2, close,
                 1000.0, ema9[-1], ema21[-1], 0.01 * side, vwap, rsi, 50.0,
                 32.0, 30.0, 35.0, pdi, mdi, 0.2, 0.20, rvol, 1, 0,
                 0.5, 0.8 if side > 0 else 0.2, 2.0)
    return df, f, SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "HYBRID", tick=0.05)


def test_hybrid_adx_floor_is_28_and_other_filters_remain_active():
    for side in (1, -1):
        df, f, info = case(side)
        f.adx = 28.0
        sig, reason = evaluate(info, df, f, Ctx())
        assert reason is None and sig is not None

        f.adx = 27.99
        sig, reason = evaluate(info, df, f, Ctx())
        assert sig is None and reason == "adx_min"


def test_hybrid_call_requires_rvol_and_vwap_distance():
    df, f, info = case(1)
    sig, reason = evaluate(info, df, f, Ctx())
    assert reason is None and sig.side == "LONG"
    f.vwap = 99.0
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "call_vwap_distance"


def test_hybrid_put_preserves_tier_b_when_neither_optional_strength_condition_passes():
    df, f, info = case(-1)
    sig, reason = evaluate(info, df, f, Ctx())
    assert reason is None and sig.side == "SHORT"
    assert sig.indicator_snapshot["hybrid_tier"] == "B"


def test_hybrid_rejects_high_atr_percent():
    df, f, info = case(1)
    f.atr_pct = 0.41
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "atr_pct_max"


def test_hybrid_fails_closed_when_directional_indicators_are_missing():
    df, f, info = case(1)
    f.pdi = float("nan")
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "invalid_market_data"


def test_hybrid_fails_closed_when_rvol_or_atr_percent_is_missing():
    df, f, info = case(1)
    f.rvol = float("nan")
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "invalid_market_data"

    df, f, info = case(1)
    f.atr_pct = float("nan")
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "invalid_market_data"
