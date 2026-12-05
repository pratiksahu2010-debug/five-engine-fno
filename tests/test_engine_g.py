from datetime import timedelta

import pandas as pd

from app.common import Ctx, SymbolInfo
from app.indicators import Features
from app.signal_engines.opening_range import evaluate


def case(breakout=True, previous_already_outside=False):
    idx = pd.date_range("2026-11-03 09:15", periods=5, freq="5min", tz="Asia/Kolkata")
    highs = [101.0, 102.0, 101.5, 103.5 if previous_already_outside else 101.0, 104.0 if breakout else 102.0]
    lows = [99.0, 99.5, 98.5, 102.5 if previous_already_outside else 99.0, 102.0 if breakout else 99.0]
    closes = [100.0, 101.0, 100.0, 103.0 if previous_already_outside else 100.0, 103.0 if breakout else 101.0]
    df = pd.DataFrame({"open": closes, "high": highs, "low": lows, "close": closes}, index=idx)
    ts = idx[-1]
    f = Features(ts, ts + timedelta(minutes=5), closes[-1], highs[-1], lows[-1], closes[-1],
                 1500.0, 103.0, 101.0, 0.2, 100.0, 60.0, 50.0, 24.0, 22.0, 27.0,
                 28.0, 10.0, 1.0, 0.97, 1.4, 0, None, 0.6, 0.8, 2.0)
    return df, f, SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "G", tick=0.05)


def test_g_accepts_breakout_after_three_or_bars():
    df, f, info = case(True)
    sig, reason = evaluate(info, df, f, Ctx())
    assert reason is None and sig.module == "G" and sig.side == "LONG"


def test_g_rejects_price_inside_opening_range():
    df, f, info = case(False)
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "opening_range_not_broken"


def test_g_requires_exact_first_three_bars():
    df, f, info = case(True)
    df = df.drop(df.index[1])
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "opening_range_incomplete"


def test_g_rejects_a_late_bar_after_the_range_was_already_broken():
    df, f, info = case(True, previous_already_outside=True)
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "breakout_not_fresh"


def test_g_fails_closed_when_directional_indicators_are_missing():
    df, f, info = case(True)
    f.pdi = float("nan")
    sig, reason = evaluate(info, df, f, Ctx())
    assert sig is None and reason == "invalid_confirmation_data"
