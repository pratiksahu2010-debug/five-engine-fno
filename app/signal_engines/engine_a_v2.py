"""Engine A V2 research implementation.

This module is deliberately isolated from live dispatch until next-open execution,
stop/target management and walk-forward results are validated. It evaluates only
completed 5-minute bars and returns a setup; a trade is created only when the
following bar's open is available.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from ..common import Signal, SymbolInfo
from ..indicators import Features
from .base import directional_round

ENGINE_ID = "A"
ENGINE_VERSION = "2.0.0"


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return default if raw is None or raw.strip() == "" else float(raw)


@dataclass(frozen=True)
class SideConfig:
    rsi_min: Optional[float]
    rsi_max: Optional[float]
    adx_min: float
    rvol_min: float
    max_vwap_atr: float


@dataclass(frozen=True)
class EngineAV2Config:
    pullback_atr: float = 0.10
    call: SideConfig = SideConfig(55.0, None, 25.0, 1.50, 1.50)
    put: SideConfig = SideConfig(None, 50.0, 30.0, 1.20, 2.00)
    rvol_period: int = 20
    score_threshold: int = 60
    stop_min_atr: float = 0.50
    stop_max_atr: float = 2.50
    call_fixed_stop_atr: float = 2.00
    put_swing_buffer_atr: float = 0.10
    target_r: float = 1.00
    max_signal_range_atr: float = 1.50

    @classmethod
    def from_env(cls) -> "EngineAV2Config":
        return cls(
            pullback_atr=_float("A2_PULLBACK_ATR", 0.10),
            call=SideConfig(_float("A2_CALL_RSI_MIN", 55.0), None, _float("A2_CALL_ADX_MIN", 25.0),
                            _float("A2_CALL_RVOL_MIN", 1.50),
                            _float("A2_CALL_MAX_VWAP_ATR", 1.50)),
            put=SideConfig(None, _float("A2_PUT_RSI_MAX", 50.0), _float("A2_PUT_ADX_MIN", 30.0),
                           _float("A2_PUT_RVOL_MIN", 1.20),
                           _float("A2_PUT_MAX_VWAP_ATR", 2.00)),
            rvol_period=max(2, int(_float("A2_RVOL_PERIOD", 20))),
            score_threshold=max(0, min(100, int(_float("A2_SCORE_MIN", 60)))),
            stop_min_atr=_float("A2_STOP_MIN_ATR", 0.50),
            stop_max_atr=_float("A2_STOP_MAX_ATR", 2.50),
            call_fixed_stop_atr=_float("A2_CALL_STOP_ATR", 2.00),
            put_swing_buffer_atr=_float("A2_PUT_SWING_BUFFER_ATR", 0.10),
            target_r=_float("A2_TARGET_R", 1.00),
            max_signal_range_atr=_float("A2_MAX_SIGNAL_RANGE_ATR", 1.50),
            max_signal_range_atr=_float("A2_MAX_SIGNAL_RANGE_ATR", 1.50),
        )


@dataclass
class Setup:
    side: str
    bar_ts: pd.Timestamp
    signal_close: float
    atr: float
    score: int
    rvol: float
    vwap_extension_atr: float
    swing_low: float
    swing_high: float
    ema21: float
    atr_pct: float
    signal_low: float
    signal_high: float
    checks: dict[str, bool]
    reasons: list[str]


DEFAULT_CONFIG = EngineAV2Config.from_env()


def _rvol20(df: pd.DataFrame, period: int) -> float:
    """Current completed-bar volume divided by the prior N completed bars' mean."""
    if "volume" not in df or len(df) < period + 1:
        return float("nan")
    volumes = pd.to_numeric(df["volume"].iloc[-period-1:-1], errors="coerce")
    baseline = float(volumes.mean())
    current = float(df["volume"].iloc[-1])
    if not math.isfinite(baseline) or baseline <= 0 or not math.isfinite(current):
        return float("nan")
    return current / baseline


def _score(checks: dict[str, bool]) -> int:
    weights = {
        "ema_trend": 20, "vwap": 20, "rsi": 15, "adx": 15,
        "di": 10, "rvol": 10, "pullback_recovery": 10,
    }
    return sum(weight for name, weight in weights.items() if checks.get(name, False))


def evaluate_setup(
    df: pd.DataFrame,
    f: Features,
    config: EngineAV2Config = DEFAULT_CONFIG,
) -> tuple[Optional[Setup], Optional[str], dict[str, bool]]:
    """Evaluate a setup on the latest completed bar; no future candle is read."""
    required = ("open", "high", "low", "close", "volume", "ema21")
    if not isinstance(df.index, pd.DatetimeIndex) or len(df) < config.rvol_period + 1:
        return None, "insufficient_history", {}
    if any(column not in df.columns for column in required):
        return None, "missing_indicator_columns", {}
    if "complete" in df.columns and not bool(df["complete"].iloc[-1]):
        return None, "incomplete_signal_candle", {}
    values = (f.open, f.high, f.low, f.close, f.ema9, f.ema21, f.vwap,
              f.rsi, f.adx, f.pdi, f.mdi, f.atr)
    if not all(math.isfinite(float(value)) for value in values) or f.atr <= 0:
        return None, "invalid_indicator_data", {}
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        return None, "invalid_candle_sequence", {}
    if len(df) >= 2 and df.index[-1].date() != df.index[-2].date():
        # Session transitions are allowed, but a pullback may not use prior-day
        # extrema as its signal candle; all pullback tests below use only latest bar.
        pass

    call_trend = f.ema9 > f.ema21 and f.close > f.vwap and f.pdi > f.mdi
    put_trend = f.ema9 < f.ema21 and f.close < f.vwap and f.mdi > f.pdi
    if not call_trend and not put_trend:
        checks = {"ema_trend": f.ema9 > f.ema21 if f.ema9 != f.ema21 else False,
                  "vwap": (f.close > f.vwap if f.ema9 >= f.ema21 else f.close < f.vwap),
                  "di": f.pdi != f.mdi}
        return None, "trend_vwap_or_di_alignment", checks

    side = 1 if call_trend else -1
    cfg = config.call if side > 0 else config.put
    candle = df.iloc[-1]
    low, high = float(candle["low"]), float(candle["high"])
    # Price must trade within 0.1 ATR of EMA21 and close back through it.
    approached = (low <= f.ema21 + config.pullback_atr * f.atr
                  and high >= f.ema21 - config.pullback_atr * f.atr)
    recovery = f.close > f.ema21 and f.close > f.open if side > 0 else (
        f.close < f.ema21 and f.close < f.open
    )
    rsi_ok = (f.rsi >= cfg.rsi_min if side > 0 else f.rsi <= cfg.rsi_max)
    adx_ok = f.adx >= cfg.adx_min
    di_ok = f.pdi > f.mdi if side > 0 else f.mdi > f.pdi
    rvol = _rvol20(df, config.rvol_period)
    rvol_ok = math.isfinite(rvol) and rvol >= cfg.rvol_min
    extension = abs(f.close - f.vwap) / f.atr
    vwap_extension_ok = math.isfinite(extension) and extension <= cfg.max_vwap_atr
    range_atr = (high - low) / f.atr
    not_exhausted = math.isfinite(range_atr) and range_atr <= config.max_signal_range_atr

    checks = {
        "ema_trend": f.ema9 > f.ema21 if side > 0 else f.ema9 < f.ema21,
        "vwap": f.close > f.vwap if side > 0 else f.close < f.vwap,
        "rsi": bool(rsi_ok),
        "adx": bool(adx_ok),
        "di": bool(di_ok),
        "rvol": bool(rvol_ok),
        "pullback_recovery": bool(approached and recovery),
        "vwap_extension": bool(vwap_extension_ok),
        "not_exhausted": bool(not_exhausted),
    }
    score = _score(checks)
    mandatory = ("ema_trend", "vwap", "rsi", "adx", "di", "rvol", "pullback_recovery")
    failed = [name for name in mandatory if not checks[name]]
    if not checks["vwap_extension"]:
        failed.append("vwap_extension")
    if not checks["not_exhausted"]:
        failed.append("signal_range_extension")
    if failed:
        return None, ",".join(failed), checks
    if score < config.score_threshold:
        return None, "score_below_threshold", checks

    side_name = "LONG" if side > 0 else "SHORT"
    reasons = [
        f"EMA9/EMA21 trend aligned for {side_name}",
        f"Close on correct side of session VWAP; extension={extension:.2f} ATR",
        f"EMA21 pullback approached within {config.pullback_atr:.2f} ATR and recovered",
        f"RSI={f.rsi:.1f}; ADX={f.adx:.1f}; +DI={f.pdi:.1f}; -DI={f.mdi:.1f}",
        f"RVOL20={rvol:.2f}; score={score}/100",
    ]
    setup = Setup(
        side=side_name, bar_ts=f.bar_ts, signal_close=f.close, atr=f.atr,
        score=score, rvol=rvol, vwap_extension_atr=extension,
        swing_low=float(df["low"].iloc[-3:].min()),
        swing_high=float(df["high"].iloc[-3:].max()),
        ema21=f.ema21, atr_pct=f.atr_pct, signal_low=low, signal_high=high,
        checks=checks, reasons=reasons,
    )
    return setup, None, checks


def build_next_open_signal(
    info: SymbolInfo,
    setup: Setup,
    next_bar_open: float,
    config: EngineAV2Config = DEFAULT_CONFIG,
    stop_method: str = "candidate_default",
    target_r: Optional[float] = None,
) -> Optional[Signal]:
    """Build a signal only after the next candle open is known.

    CALL default is 2 ATR fixed. PUT default is signal swing high + 0.1 ATR.
    Other stop methods are exposed for replay comparison, not auto-selected.
    """
    entry = float(next_bar_open)
    if not math.isfinite(entry) or entry <= 0:
        return None
    side = 1 if setup.side == "LONG" else -1
    atr = setup.atr
    method = stop_method.lower()
    if method in ("fixed_atr", "candidate_default") and side > 0:
        stop = entry - config.call_fixed_stop_atr * atr
    elif method == "candidate_default" and side < 0:
        stop = setup.signal_high + config.put_swing_buffer_atr * atr
    elif method == "fixed_atr":
        stop = entry - side * 2.0 * atr
    elif method == "swing_atr":
        stop = setup.swing_low - config.put_swing_buffer_atr * atr if side > 0 else (
            setup.swing_high + config.put_swing_buffer_atr * atr
        )
    elif method == "ema21":
        stop = setup.ema21 - 0.1 * atr if side > 0 else setup.ema21 + 0.1 * atr
    elif method == "atr_adaptive":
        adaptive_atr = max(config.stop_min_atr, min(config.stop_max_atr, 1.0 + 0.5 * max(0.0, setup.atr_pct)))
        stop = entry - side * adaptive_atr * atr
    elif method == "hybrid":
        structural = setup.swing_low - 0.1 * atr if side > 0 else setup.swing_high + 0.1 * atr
        atr_stop = entry - side * 1.5 * atr
        stop = min(structural, atr_stop) if side > 0 else max(structural, atr_stop)
    else:
        raise ValueError(f"unknown stop method: {stop_method}")

    risk = abs(entry - stop)
    risk_atr = risk / atr
    if (not math.isfinite(risk_atr) or risk <= 0
            or risk_atr < config.stop_min_atr or risk_atr > config.stop_max_atr
            or (side > 0 and not stop < entry) or (side < 0 and not stop > entry)):
        return None
    reward = config.target_r if target_r is None else float(target_r)
    if not math.isfinite(reward) or reward <= 0:
        return None
    tick = float(info.tick or 0.05)
    entry = directional_round(entry, tick, "up" if side > 0 else "down")
    stop = directional_round(stop, tick, "down" if side > 0 else "up")
    risk = abs(entry - stop)
    tp1 = directional_round(entry + side * reward * risk, tick,
                             "up" if side > 0 else "down")
    tp2 = directional_round(entry + side * 2.0 * risk, tick,
                             "up" if side > 0 else "down")
    if side > 0 and not stop < entry < tp1 < tp2:
        return None
    if side < 0 and not stop > entry > tp1 > tp2:
        return None
    signal = Signal(
        ENGINE_ID, info.symbol, setup.side, setup.bar_ts,
        entry, stop, tp1, tp2, atr, setup.score,
        f"a2_{setup.side.lower()}_ema21_pullback_{stop_method}",
        setup.reasons + [f"Next-bar-open entry={entry:.2f}; stop={stop:.2f}; target={reward:.2f}R"],
        info,
    )
    signal.indicator_snapshot = {
        "engine_id": ENGINE_ID, "engine_version": ENGINE_VERSION,
        "entry_mode": "NEXT_5M_BAR_OPEN", "stop_method": stop_method,
        "target_r": reward, "rvol20": setup.rvol,
        "vwap_extension_atr": setup.vwap_extension_atr,
        "score": setup.score, "checks": dict(setup.checks),
    }
    return signal
