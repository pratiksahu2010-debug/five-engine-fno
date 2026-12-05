"""Engine D — fresh 12-bar Donchian breakout with trend, ADX and relative-volume confirmation."""
from __future__ import annotations

import math
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from .base import build_signal

ENGINE_ID = "D"
ENGINE_VERSION = "1.0.0"


def evaluate(info: SymbolInfo, df: pd.DataFrame, f: Features, ctx: Ctx | None = None):
    if len(df) < 14 or not isinstance(df.index, pd.DatetimeIndex):
        return None, "insufficient_history"
    if not all(c in df.columns for c in ("high", "low", "close")):
        return None, "missing_ohlc"
    if not math.isfinite(f.atr) or f.atr <= 0:
        return None, "invalid_atr"
    if not all(math.isfinite(value) for value in (f.ema9, f.ema21, f.close, f.vwap, f.rsi, f.pdi, f.mdi, f.adx, f.rvol)):
        return None, "invalid_confirmation_data"
    prior = df.iloc[-13:-1]       # 12 completed bars; signal bar excluded
    prior_before = df.iloc[-14:-2]  # prior channel used to test freshness
    if len(prior) != 12 or len(prior_before) != 12:
        return None, "insufficient_channel"
    channel_high = float(pd.to_numeric(prior["high"], errors="coerce").max())
    channel_low = float(pd.to_numeric(prior["low"], errors="coerce").min())
    old_high = float(pd.to_numeric(prior_before["high"], errors="coerce").max())
    old_low = float(pd.to_numeric(prior_before["low"], errors="coerce").min())
    previous_close = float(df["close"].iloc[-2])
    if not all(math.isfinite(x) for x in (channel_high, channel_low, old_high, old_low, previous_close)):
        return None, "invalid_channel"

    if f.close > channel_high:
        side = 1
        if previous_close > old_high:
            return None, "breakout_not_fresh"
        if not (f.ema9 > f.ema21 and f.close > f.vwap):
            return None, "trend_alignment"
        if f.rsi <= 55:
            return None, "rsi_direction"
        if not math.isfinite(f.adx) or f.adx <= 18:
            return None, "adx_min"
        if not math.isfinite(f.rvol) or f.rvol < 1.5:
            return None, "rvol_min"
        if f.pdi <= f.mdi:
            return None, "di_direction"
    elif f.close < channel_low:
        side = -1
        if previous_close < old_low:
            return None, "breakout_not_fresh"
        if not (f.ema9 < f.ema21 and f.close < f.vwap):
            return None, "trend_alignment"
        if f.rsi >= 45:
            return None, "rsi_direction"
        if f.adx <= 18:
            return None, "adx_min"
        if f.rvol < 1.5:
            return None, "rvol_min"
        if f.mdi <= f.pdi:
            return None, "di_direction"
    else:
        return None, "channel_not_broken"

    sig = build_signal(
        info, f, ENGINE_ID, side, 82, "donchian_12_fresh_breakout",
        [f"Fresh close beyond prior 12-bar {'high' if side > 0 else 'low'}",
         "EMA9/EMA21 and session VWAP aligned",
         f"RSI {f.rsi:.1f}; ADX {f.adx:.1f}; RVOL {f.rvol:.2f}",
         "+DI leads" if side > 0 else "-DI leads"],
    )
    if sig:
        sig.indicator_snapshot.update({"donchian_12_high": channel_high,
                                       "donchian_12_low": channel_low,
                                       "previous_channel_high": old_high,
                                       "previous_channel_low": old_low})
    return (sig, None) if sig else (None, "invalid_levels")
