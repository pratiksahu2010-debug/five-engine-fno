"""Research-only Engine A V2 completed-candle exit management helpers."""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class StopUpdate:
    stop: float
    partial_fraction: float = 0.0
    activated: bool = False


def update_dynamic_stop(
    method: str,
    side: str,
    entry: float,
    initial_stop: float,
    current_stop: float,
    close: float,
    atr: float,
    ema9: float,
    best_favorable_r: float,
    risk_points: float,
    *,
    breakeven_cost_points: float = 0.0,
    atr_trail_multiple: float = 1.5,
    ema_buffer_atr: float = 0.1,
) -> StopUpdate:
    """Update a stop after a completed candle; the result applies to the next bar.

    The caller must calculate best_favorable_r using completed bars only. Stops
    are monotonic: LONG stops never decrease and SHORT stops never increase.
    """
    direction = 1 if str(side).upper() in ("LONG", "CALL", "CE", "1") else -1
    values = (entry, initial_stop, current_stop, close, atr, ema9,
              best_favorable_r, risk_points, breakeven_cost_points,
              atr_trail_multiple, ema_buffer_atr)
    if not all(math.isfinite(float(x)) for x in values):
        raise ValueError("dynamic stop inputs must be finite")
    if entry <= 0 or atr <= 0 or risk_points <= 0 or breakeven_cost_points < 0:
        raise ValueError("invalid dynamic stop price/risk input")

    method = method.lower()
    candidate = current_stop
    partial = 0.0
    activated = False
    if method == "fixed":
        candidate = current_stop
    elif method == "breakeven":
        if best_favorable_r >= 0.75:
            true_breakeven = entry + direction * breakeven_cost_points
            candidate = max(current_stop, true_breakeven) if direction > 0 else min(
                current_stop, true_breakeven
            )
            activated = True
    elif method == "atr_trailing":
        if best_favorable_r >= 1.0:
            trail = close - direction * atr_trail_multiple * atr
            candidate = max(current_stop, trail) if direction > 0 else min(
                current_stop, trail
            )
            activated = True
    elif method == "ema9_trailing":
        if best_favorable_r >= 1.0:
            trail = ema9 - direction * ema_buffer_atr * atr
            candidate = max(current_stop, trail) if direction > 0 else min(
                current_stop, trail
            )
            activated = True
    elif method == "partial_1r_to_2r":
        if best_favorable_r >= 1.0:
            candidate = max(current_stop, entry) if direction > 0 else min(
                current_stop, entry
            )
            partial = 0.5
            activated = True
    else:
        raise ValueError(f"unknown exit management method: {method}")

    # Defensive invariant: never move a stop away from price/risk.
    candidate = max(current_stop, candidate) if direction > 0 else min(
        current_stop, candidate
    )
    if direction > 0 and candidate >= close:
        candidate = current_stop
    elif direction < 0 and candidate <= close:
        candidate = current_stop
    return StopUpdate(float(candidate), partial, activated)
