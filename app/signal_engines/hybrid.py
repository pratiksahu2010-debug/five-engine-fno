"""Hybrid engine — tight EMA crossover, VWAP, ADX/RSI and volatility regime."""
from __future__ import annotations

import math
from datetime import time
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from .base import build_signal, fresh_cross

ENGINE_ID = "HYBRID"
ENGINE_VERSION = "1.0.0"


def evaluate(info: SymbolInfo, df: pd.DataFrame, f: Features, ctx: Ctx | None = None):
    if not isinstance(df.index, pd.DatetimeIndex) or len(df) < 3:
        return None, "insufficient_history"
    if not (time(10, 0) <= f.bar_end.time() <= time(14, 0)):
        return None, "time_window"
    if (not all(math.isfinite(x) for x in (
            f.atr, f.atr_pct, f.close, f.vwap, f.ema9, f.ema21,
            f.rsi, f.pdi, f.mdi, f.rvol
    )) or f.atr <= 0 or f.atr_pct < 0 or f.close <= 0 or f.vwap <= 0):
        return None, "invalid_market_data"
    # Approved HYBRID adjustment: ADX floor 28. All other filters unchanged.
    if not math.isfinite(f.adx) or f.adx < 28:
        return None, "adx_min"
    ema_gap_pct = abs(f.ema9 - f.ema21) / f.close * 100.0
    if ema_gap_pct > 0.05:
        return None, "ema_gap_max"
    vwap_distance_pct = abs(f.close - f.vwap) / f.vwap * 100.0

    if f.ema9 > f.ema21 and f.close > f.vwap:
        side = 1
        if not 55 <= f.rsi <= 62:
            return None, "rsi_direction"
        if f.pdi <= f.mdi:
            return None, "di_direction"
        if f.atr_pct > 0.40:
            return None, "atr_pct_max"
        if not math.isfinite(f.rvol) or f.rvol < 1.0:
            return None, "call_rvol_min"
        if vwap_distance_pct > 0.30:
            return None, "call_vwap_distance"
        tier = "A"
    elif f.ema9 < f.ema21 and f.close < f.vwap:
        side = -1
        if not 35 <= f.rsi <= 50:
            return None, "rsi_direction"
        if f.mdi <= f.pdi:
            return None, "di_direction"
        if f.atr_pct > 0.40:
            return None, "atr_pct_max"
        tier = "A" if (f.rvol >= 1.0 or vwap_distance_pct <= 0.30) else "B"
    else:
        return None, "ema_vwap_alignment"

    if not fresh_cross(df, side, max_age=2):
        return None, "fresh_cross_missing"
    sig = build_signal(
        info, f, ENGINE_ID, side, 88 if tier == "A" else 80,
        "hybrid_tight_ema_cross",
        [f"Fresh EMA9/EMA21 cross; EMA gap {ema_gap_pct:.3f}%",
         f"ADX {f.adx:.1f}; RSI {f.rsi:.1f}; ATR {f.atr_pct:.3f}%",
         f"VWAP distance {vwap_distance_pct:.3f}%; RVOL {f.rvol:.2f}",
         f"Hybrid PUT/side tier {tier}" if side < 0 else "Hybrid CALL tier A"],
    )
    if sig:
        sig.indicator_snapshot.update({
            "hybrid_tier": tier, "ema_gap_pct": ema_gap_pct,
            "vwap_distance_pct": vwap_distance_pct,
            "atr_pct": f.atr_pct, "rvol": f.rvol,
        })
    return (sig, None) if sig else (None, "invalid_levels")
