"""Engine A — fresh EMA9/EMA21 crossover with VWAP, RSI, ADX and DI confirmation."""
from __future__ import annotations

import math
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from .base import build_signal, fresh_cross

ENGINE_ID = "A"
ENGINE_VERSION = "1.2.0"



def _directional_adx_profile_ok(side: int, adx: float) -> bool:
    """Data-tested Engine A trend-strength band for each direction."""
    if side > 0:
        return adx >= 40.0
    return 30.0 <= adx < 35.0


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
        # Keep only the stronger LONG trend regime supported by the replay.
        if not _directional_adx_profile_ok(side, f.adx):
            return None, "long_adx_min_40"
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
        # The SHORT side performed best in the bounded ADX 30–35 regime;
        # higher ADX bands were materially weaker in the historical split.
        if not _directional_adx_profile_ok(side, f.adx):
            return None, "short_adx_band_30_35"
        if not 32 <= f.rsi <= 48:
            return None, "rsi_direction"
        if f.mdi <= f.pdi:
            return None, "di_direction"
    else:
        return None, "ema_vwap_alignment"
    trigger = "long_adx40_closepos80" if side > 0 else "short_adx30_35_band"
    reasons = [
        "Fresh EMA9/EMA21 crossover within the last 3 completed bars",
        "Close aligned with session VWAP",
        f"RSI {f.rsi:.1f} in the directional A-engine band",
        (f"ADX {f.adx:.1f} (LONG minimum 40)" if side > 0
         else f"ADX {f.adx:.1f} (SHORT research band 30–35)"),
        "+DI leads" if side > 0 else "-DI leads",
    ]
    if side > 0:
        reasons.append(f"Completed candle closed in upper {100 * (1 - f.close_pos):.0f}% of range")
    sig = build_signal(info, f, ENGINE_ID, side, 85, trigger, reasons)
    if sig is None:
        return None, "invalid_levels"
    sig.indicator_snapshot["engine_version"] = ENGINE_VERSION
    sig.indicator_snapshot["entry_profile"] = (
        "LONG_ADX40_CLOSEPOS80" if side > 0 else "SHORT_ADX30_TO_35"
    )
    sig.indicator_snapshot["body_frac"] = f.body_frac
    sig.indicator_snapshot["close_pos"] = f.close_pos
    return sig, None
