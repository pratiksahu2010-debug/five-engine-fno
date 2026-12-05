from datetime import timedelta

import pandas as pd

from app.common import Ctx, SymbolInfo
from app.indicators import Features
from app.signal_engines.donchian import evaluate


def case(side=1, previous_already_broke=False):
    idx = pd.date_range("2026-11-03 10:00", periods=20, freq="5min", tz="Asia/Kolkata")
    highs = [100.0] * 20
    lows = [98.0] * 20
    closes = [99.0] * 20
    if previous_already_broke:
        highs[-2] = 102.0
        closes[-2] = 101.0
    if side > 0:
        highs[-1], lows[-1], closes[-1] = 104.0, 101.0, 103.0
        ema9, ema21, vwap, rsi, pdi, mdi = 103.0, 101.0, 100.0, 60.0, 30.0, 10.0
    else:
        highs[-1], lows[-1], closes[-1] = 99.0, 95.0, 96.0
        ema9, ema21, vwap, rsi, pdi, mdi = 97.0, 99.0, 100.0, 40.0, 10.0, 30.0
    df = pd.DataFrame({"open": closes, "high": highs, "low": lows, "close": closes}, index=idx)
    ts = idx[-1]
    f = Features(ts, ts + timedelta(minutes=5), closes[-1], highs[-1], lows[-1], closes[-1],
                 2000.0, ema9, ema21, 0.2 * side, vwap, rsi, 50.0, 22.0, 20.0, 25.0,
                 pdi, mdi, 1.0, 1.04, 1.7, 0, None, 0.6, 0.8 if side > 0 else 0.2, 3.0)
    return df, f, SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "D", tick=0.05)


def test_d_accepts_fresh_upside_breakout():
    df, f, info = case(1)
    sig, reason = evaluate(info, df, f, Ctx())
    assert reason is None and sig.module == "D" and sig.side == "LONG"


def test_d_rejects_prior_bar_already_outside_channel():
    df, f, info = case(1, True)
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "breakout_not_fresh"


def test_d_requires_relative_volume():
    df, f, info = case(1)
    f.rvol = 1.2
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "rvol_min"


def test_d_fails_closed_when_confirmation_indicators_are_missing():
    df, f, info = case(-1)
    f.adx = float("nan")
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "invalid_confirmation_data"
