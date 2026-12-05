"""Engine A — fresh EMA9/EMA21 crossover with VWAP, RSI, ADX and DI confirmation."""
from __future__ import annotations

import math
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from .base import build_signal, fresh_cross

ENGINE_ID = "A"
ENGINE_VERSION = "1.1.0"


def evaluate(info: SymbolInfo, df: pd.DataFrame, f: Features, ctx: Ctx | None = None):
    if not isinstance(df.index, pd.DatetimeIndex) or len(df) < 3:
        return None, "insufficient_history"
    if not math.isfinite(f.atr) or f.atr <= 0:
        return None, "invalid_atr"
    if not all(math.isfinite(value) for value in (f.ema9, f.ema21, f.close, f.vwap, f.rsi, f.pdi, f.mdi)):
        return None, "invalid_confirmation_data"
    if not math.isfinite(f.adx) or f.adx < 20:
        return None, "adx_min"
    if f.ema9 > f.ema21 and f.close > f.vwap:
        side = 1
        if not fresh_cross(df, side, max_age=2):
            return None, "fresh_cross_missing"
        # Research-backed stricter LONG profile: stronger trend plus a decisive
        # completed-candle close near its high. SHORT rules remain unchanged.
        if f.adx < 30:
            return None, "long_adx_min_30"
        if f.close_pos < 0.80:
            return None, "long_close_position"
        if not 52 <= f.rsi <= 68:
            return None, "rsi_direction"
        if f.pdi <= f.mdi:
            return None, "di_direction"
    elif f.ema9 < f.ema21 and f.close < f.vwap:
        side = -1
        if not fresh_cross(df, side, max_age=2):
            return None, "fresh_cross_missing"
        if not 32 <= f.rsi <= 48:
            return None, "rsi_direction"
        if f.mdi <= f.pdi:
            return None, "di_direction"
    else:
        return None, "ema_vwap_alignment"
    trigger = "strict_long_adx30_closepos80" if side > 0 else "fresh_ema9_21_cross"
    reasons = [
        "Fresh EMA9/EMA21 crossover within the last 3 completed bars",
        "Close aligned with session VWAP",
        f"RSI {f.rsi:.1f} in the directional A-engine band",
        f"ADX {f.adx:.1f} (minimum {30 if side > 0 else 20})",
        "+DI leads" if side > 0 else "-DI leads",
    ]
    if side > 0:
        reasons.append(f"Completed candle closed in upper {100 * (1 - f.close_pos):.0f}% of range")
    sig = build_signal(info, f, ENGINE_ID, side, 85, trigger, reasons)
    if sig is None:
        return None, "invalid_levels"
    sig.indicator_snapshot["engine_version"] = ENGINE_VERSION
    sig.indicator_snapshot["entry_profile"] = (
        "LONG_ADX30_CLOSEPOS80" if side > 0 else "SHORT_BASELINE"
    )
    sig.indicator_snapshot["body_frac"] = f.body_frac
    sig.indicator_snapshot["close_pos"] = f.close_pos
    return sig, None
