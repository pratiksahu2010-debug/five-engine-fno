"""Morning V1 — 09:45–11:00 fresh 20-bar breakout with completed 15m EMA20 context."""
from __future__ import annotations

import math
from datetime import time
import pandas as pd

from ..common import Ctx, Signal, SymbolInfo
from ..indicators import Features
from ..morning_breakout_research import add_morning_breakout_features
from .base import build_signal

ENGINE_ID = "MORNING_V1"
ENGINE_VERSION = "1.0.0"
LOOKBACK = 20


def evaluate(info: SymbolInfo, df: pd.DataFrame, f: Features, ctx: Ctx | None = None):
    if not isinstance(df.index, pd.DatetimeIndex) or len(df) < LOOKBACK + 2:
        return None, "insufficient_history"
    if not (time(9, 45) <= f.bar_end.time() <= time(11, 0)):
        return None, "time_window"
    if not math.isfinite(f.atr) or f.atr <= 0 or not math.isfinite(f.volume) or f.volume <= 0:
        return None, "invalid_atr_or_volume"
    if not all(math.isfinite(value) for value in (f.ema9, f.ema21, f.close, f.vwap, f.pdi, f.mdi, f.body_frac, f.close_pos)):
        return None, "invalid_confirmation_data"
    try:
        enriched = df if {"rvol20", "bias15"}.issubset(df.columns) else add_morning_breakout_features(df)
        row = enriched.iloc[-1]
        rvol20 = float(row["rvol20"])
        bias15 = int(row["bias15"])
    except (KeyError, TypeError, ValueError, IndexError):
        return None, "morning_features_unavailable"
    if not math.isfinite(rvol20) or rvol20 <= 1.5:
        return None, "rvol20_min"
    if not math.isfinite(f.adx) or f.adx <= 28:
        return None, "adx_min"
    if bias15 not in (-1, 1):
        return None, "completed_15m_bias"

    prior = enriched.iloc[-(LOOKBACK + 1):-1]
    prior_before = enriched.iloc[-(LOOKBACK + 2):-2]
    if len(prior) != LOOKBACK or len(prior_before) != LOOKBACK:
        return None, "insufficient_breakout_window"
    hh = float(pd.to_numeric(prior["high"], errors="coerce").max())
    ll = float(pd.to_numeric(prior["low"], errors="coerce").min())
    old_hh = float(pd.to_numeric(prior_before["high"], errors="coerce").max())
    old_ll = float(pd.to_numeric(prior_before["low"], errors="coerce").min())
    previous_close = float(enriched["close"].iloc[-2])
    if not all(math.isfinite(x) for x in (hh, ll, old_hh, old_ll, previous_close)):
        return None, "invalid_breakout_window"
    candle_range = f.high - f.low
    if candle_range <= 0 or f.body_frac < 0.50:
        return None, "candle_body"

    if (f.close > hh and previous_close <= old_hh and f.ema9 > f.ema21
            and f.close > f.vwap and f.pdi > f.mdi and bias15 > 0
            and f.close > f.open and f.close_pos >= 0.70):
        extension = (f.close - hh) / f.atr
        side = 1
    elif (f.close < ll and previous_close >= old_ll and f.ema9 < f.ema21
          and f.close < f.vwap and f.mdi > f.pdi and bias15 < 0
          and f.close < f.open and f.close_pos <= 0.30):
        extension = (ll - f.close) / f.atr
        side = -1
    else:
        return None, "breakout_alignment"
    if extension > 0.75:
        return None, "extension_atr"

    sig = build_signal(
        info, f, ENGINE_ID, side, 90, "morning_v1_fresh_20bar_breakout",
        [f"Fresh prior 20-bar {'high' if side > 0 else 'low'} breakout",
         "EMA9/EMA21 and session VWAP aligned",
         f"RVOL20 {rvol20:.2f}; ADX {f.adx:.1f}; completed 15m EMA20 bias aligned",
         f"Conviction candle body {f.body_frac:.0%}; extension {extension:.2f} ATR"],
    )
    if sig:
        sig.indicator_snapshot.update({
            "rvol20": rvol20, "bias15": bias15, "breakout_high_20": hh,
            "breakout_low_20": ll, "extension_atr": extension,
            "native_stop_research_atr": 2.5,
        })
    return (sig, None) if sig else (None, "invalid_levels")
