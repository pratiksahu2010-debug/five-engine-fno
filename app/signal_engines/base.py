"""Shared signal construction only; no strategy gate is shared between engines."""
from __future__ import annotations

import math

from ..common import Signal, SymbolInfo
from ..indicators import Features


def directional_round(value: float, tick: float, direction: str) -> float:
    if not math.isfinite(value):
        raise ValueError("non-finite price")
    if not tick or tick <= 0:
        return round(value, 2)
    units = value / tick
    if direction == "down":
        import math as _math
        return round(_math.floor(units + 1e-10) * tick, 6)
    import math as _math
    return round(_math.ceil(units - 1e-10) * tick, 6)


def build_signal(info: SymbolInfo, f: Features, engine_id: str, side: int,
                 score: int, trigger: str, reasons: list[str],
                 stop_atr: float = 1.2, target1_r: float = 1.5,
                 target2_r: float = 2.0) -> Signal | None:
    """Build underlying-price levels; the engine later resolves an option for display."""
    if side not in (-1, 1) or not math.isfinite(f.atr) or f.atr <= 0:
        return None
    if not all(math.isfinite(x) for x in (f.close, f.atr, stop_atr, target1_r, target2_r)):
        return None
    if stop_atr <= 0 or target1_r <= 0 or target2_r <= target1_r:
        return None
    entry = round(f.close / info.tick) * info.tick if info.tick > 0 else round(f.close, 2)
    risk = stop_atr * f.atr
    sl = directional_round(entry - side * risk, info.tick, "down" if side > 0 else "up")
    actual_risk = abs(entry - sl)
    if not math.isfinite(actual_risk) or actual_risk <= 0:
        return None
    tp1 = directional_round(entry + side * target1_r * actual_risk, info.tick,
                             "up" if side > 0 else "down")
    tp2 = directional_round(entry + side * target2_r * actual_risk, info.tick,
                             "up" if side > 0 else "down")
    if side > 0 and not sl < entry < tp1 < tp2:
        return None
    if side < 0 and not sl > entry > tp1 > tp2:
        return None
    sig = Signal(engine_id, info.symbol, "LONG" if side > 0 else "SHORT",
                 f.bar_ts, entry, sl, tp1, tp2, f.atr, int(score), trigger,
                 list(reasons), info)
    sig.indicator_snapshot = {
        "engine_id": engine_id, "engine_version": "1.0.0",
        "bar_ts": f.bar_ts.isoformat(), "ema9": f.ema9, "ema21": f.ema21,
        "vwap": f.vwap, "rsi": f.rsi, "adx": f.adx,
        "pdi": f.pdi, "mdi": f.mdi, "atr": f.atr,
        "atr_pct": f.atr_pct, "rvol": f.rvol,
    }
    return sig


def fresh_cross(df, side: int, max_age: int = 2) -> bool:
    """True only for a same-session EMA9/21 cross on the current or prior 2 bars."""
    if len(df) < max_age + 2 or "ema9" not in df or "ema21" not in df:
        return False
    # Only the current and previous max_age bars can qualify. Restrict the
    # calculation to the required prefix instead of scanning the full history.
    window = df.iloc[-(max_age + 2):]
    diff = (window["ema9"] - window["ema21"]).astype(float)
    signs = diff.apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0)).to_numpy()
    current = len(signs) - 1
    for age in range(max_age + 1):
        at = current - age
        if at <= 0:
            continue
        before, after = signs[at - 1], signs[at]
        crossed = before <= 0 and after > 0 if side > 0 else before >= 0 and after < 0
        # Both candles around the crossover and the evaluated candle must
        # belong to the same exchange session. A previous-close to opening-bar
        # EMA flip is an overnight gap, not a fresh intraday crossover.
        if (crossed
                and window.index[at - 1].date() == window.index[at].date()
                == window.index[-1].date()):
            return True
    return False
