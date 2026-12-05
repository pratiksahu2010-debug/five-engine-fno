"""Engine A — fresh EMA9/EMA21 crossover with VWAP, RSI, ADX and DI confirmation."""
from __future__ import annotations

import math
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from .base import build_signal, fresh_cross

ENGINE_ID = "A"
ENGINE_VERSION = "1.0.0"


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
        if not 52 <= f.rsi <= 68:
            return None, "rsi_direction"
        if f.pdi <= f.mdi:
            return None, "di_direction"
    elif f.ema9 < f.ema21 and f.close < f.vwap:
        side = -1
        if not 32 <= f.rsi <= 48:
            return None, "rsi_direction"
        if f.mdi <= f.pdi:
            return None, "di_direction"
    else:
        return None, "ema_vwap_alignment"
    if not fresh_cross(df, side, max_age=2):
        return None, "fresh_cross_missing"
    sig = build_signal(
        info, f, ENGINE_ID, side, 85, "fresh_ema9_21_cross",
        ["Fresh EMA9/EMA21 crossover within the last 3 completed bars",
         "Close aligned with session VWAP",
         f"RSI {f.rsi:.1f} in the directional A-engine band",
         f"ADX {f.adx:.1f} (minimum 20)",
         "+DI leads" if side > 0 else "-DI leads"],
    )
    return (sig, None) if sig else (None, "invalid_levels")
