"""Engine G — first-three-completed-bars opening-range breakout."""
from __future__ import annotations

import math
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from .base import build_signal

ENGINE_ID = "G"
ENGINE_VERSION = "1.0.0"
EXPECTED_OR_MINUTES = (9 * 60 + 15, 9 * 60 + 20, 9 * 60 + 25)


def evaluate(info: SymbolInfo, df: pd.DataFrame, f: Features, ctx: Ctx | None = None):
    if not isinstance(df.index, pd.DatetimeIndex) or len(df) < 3:
        return None, "insufficient_history"
    day = f.bar_ts.date()
    day_start = f.bar_ts.normalize() + pd.Timedelta(hours=9, minutes=15)
    session_start = int(df.index.searchsorted(day_start))
    session = df.iloc[session_start:]
    if len(session) < 3:
        return None, "opening_range_not_ready"
    first_three = session.iloc[:3]
    observed = tuple(stamp.hour * 60 + stamp.minute for stamp in first_three.index)
    if observed != EXPECTED_OR_MINUTES:
        return None, "opening_range_incomplete"
    if len(session) < 4:
        return None, "opening_range_not_ready"
    if f.bar_ts.hour * 60 + f.bar_ts.minute < 9 * 60 + 30:
        return None, "inside_opening_range"
    or_high = float(pd.to_numeric(first_three["high"], errors="coerce").max())
    or_low = float(pd.to_numeric(first_three["low"], errors="coerce").min())
    if not all(math.isfinite(x) for x in (or_high, or_low)) or or_high <= or_low:
        return None, "invalid_opening_range"
    previous_close = float(session["close"].iloc[-2])
    if not math.isfinite(previous_close):
        return None, "invalid_previous_close"
    if not all(math.isfinite(value) for value in (f.ema9, f.ema21, f.close, f.vwap, f.rsi, f.pdi, f.mdi, f.adx)):
        return None, "invalid_confirmation_data"
    if f.close > or_high:
        if previous_close > or_high:
            return None, "breakout_not_fresh"
        side = 1
        if not (f.ema9 > f.ema21 and f.close > f.vwap):
            return None, "trend_alignment"
        if f.rsi <= 50:
            return None, "rsi_direction"
        if not math.isfinite(f.adx) or f.adx < 20:
            return None, "adx_min"
        if f.pdi <= f.mdi:
            return None, "di_direction"
    elif f.close < or_low:
        if previous_close < or_low:
            return None, "breakout_not_fresh"
        side = -1
        if not (f.ema9 < f.ema21 and f.close < f.vwap):
            return None, "trend_alignment"
        if f.rsi >= 50:
            return None, "rsi_direction"
        if f.adx < 20:
            return None, "adx_min"
        if f.mdi <= f.pdi:
            return None, "di_direction"
    else:
        return None, "opening_range_not_broken"

    sig = build_signal(
        info, f, ENGINE_ID, side, 84, "opening_range_3bar_breakout",
        [f"Breakout of 09:15–09:30 IST opening range ({or_low:.2f}–{or_high:.2f})",
         "EMA9/EMA21 and session VWAP aligned",
         f"RSI {f.rsi:.1f}; ADX {f.adx:.1f}",
         "+DI leads" if side > 0 else "-DI leads"],
    )
    if sig:
        sig.indicator_snapshot.update({"opening_range_high": or_high, "opening_range_low": or_low})
    return (sig, None) if sig else (None, "invalid_levels")
