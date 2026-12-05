"""Causal offline replay for all five signal engines.

This is research-only. It never places orders and reports underlying-price R,
not option-premium P&L. Signals are evaluated on completed bars and entered
at the next completed bar's open.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import time

import pandas as pd

from .config import IST
from .common import Ctx, SymbolInfo
from .indicators import add_indicators, compute_features
from .signal_engines import ema_cross, donchian, opening_range, morning_v1, hybrid
from .signal_engines.base import directional_round

REPLAY_ENGINES = {
    "A": ema_cross,
    "D": donchian,
    "G": opening_range,
    "MORNING_V1": morning_v1,
    "HYBRID": hybrid,
}


@dataclass(frozen=True)
class ReplayConfig:
    stop_atr: float = 1.2
    target_r: float = 1.5
    max_bars: int = 12
    morning_native: bool = False
    morning_stop_atr: float = 2.5
    session_end: time = time(15, 30)
    candle_minutes: int = 5


def _validate_frame(frame: pd.DataFrame) -> pd.DataFrame:
    required = ("open", "high", "low", "close", "volume")
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("historical frame is empty")
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError("historical timestamps must be timezone-aware")
    if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
        raise ValueError("historical timestamps must be unique and ascending")
    if any(column not in frame.columns for column in required):
        raise ValueError("historical frame is missing OHLCV columns")
    out = frame.loc[:, required].copy()
    out.index = out.index.tz_convert(IST)
    values = out.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    if not all(math.isfinite(float(value)) for value in values.ravel()):
        raise ValueError("historical OHLCV contains missing or non-finite values")
    if ((out["volume"] < 0).any() or (out["high"] < out["low"]).any()
            or (out["high"] < out[["open", "close"]].max(axis=1)).any()
            or (out["low"] > out[["open", "close"]].min(axis=1)).any()):
        raise ValueError("historical OHLCV contains impossible bars")
    return out


def _simulate_one(signal, frame: pd.DataFrame, signal_pos: int,
                  info: SymbolInfo, engine_id: str, config: ReplayConfig) -> dict | None:
    entry_pos = signal_pos + 1
    if entry_pos >= len(frame):
        return None
    signal_ts = frame.index[signal_pos]
    entry_ts = frame.index[entry_pos]
    if (entry_ts.date() != signal_ts.date()
            or entry_ts - signal_ts != pd.Timedelta(minutes=config.candle_minutes)):
        return None

    side = 1 if signal.side == "LONG" else -1
    entry = float(frame["open"].iloc[entry_pos])
    atr = float(signal.atr)
    if not math.isfinite(entry) or entry <= 0 or not math.isfinite(atr) or atr <= 0:
        return None
    native_morning = engine_id == "MORNING_V1" and config.morning_native
    stop_atr = config.morning_stop_atr if native_morning else config.stop_atr
    raw_stop = entry - side * stop_atr * atr
    stop = directional_round(raw_stop, info.tick, "down" if side > 0 else "up")
    risk = abs(entry - stop)
    if not math.isfinite(risk) or risk <= 0:
        return None
    target = None if native_morning else directional_round(
        entry + side * config.target_r * risk, info.tick,
        "up" if side > 0 else "down",
    )

    if native_morning:
        same_session = [
            pos for pos in range(entry_pos, len(frame))
            if frame.index[pos].date() == signal_ts.date()
        ]
        last_pos = same_session[-1] if same_session else entry_pos - 1
    else:
        last_pos = min(len(frame) - 1, entry_pos + config.max_bars - 1)
    exit_price = None
    exit_ts = None
    exit_reason = None
    bars_held = 0
    for pos in range(entry_pos, last_pos + 1):
        ts = frame.index[pos]
        if ts.date() != signal_ts.date():
            break
        bar_end = ts + pd.Timedelta(minutes=config.candle_minutes)
        if bar_end.time() > config.session_end:
            break
        bar = frame.iloc[pos]
        op, hi, lo, close = (float(bar[key]) for key in ("open", "high", "low", "close"))
        bars_held += 1
        hit_stop = lo <= stop if side > 0 else hi >= stop
        hit_target = (hi >= target if side > 0 else lo <= target) if target is not None else False
        if hit_stop:
            # Stop-first on same-bar collisions; adverse opening gaps get worse fills.
            exit_price = min(op, stop) if side > 0 else max(op, stop)
            exit_ts, exit_reason = ts, "SL"
            break
        if hit_target:
            # Do not award a better-than-target fill on a favorable opening gap.
            exit_price = target
            exit_ts, exit_reason = ts, "TP"
            break
        if bar_end.time() >= config.session_end or pos == last_pos:
            exit_price = close
            exit_ts, exit_reason = ts, "EOD" if bar_end.time() >= config.session_end else "TIME"
            break

    if exit_price is None or exit_ts is None:
        return None
    gross_points = side * (exit_price - entry)
    return {
        "engine": engine_id,
        "symbol": info.symbol,
        "side": signal.side,
        "signal_bar_ts": signal_ts.isoformat(),
        "entry_bar_ts": entry_ts.isoformat(),
        "entry": entry,
        "stop": stop,
        "target": target,
        "exit_bar_ts": exit_ts.isoformat(),
        "exit": exit_price,
        "exit_reason": exit_reason,
        "bars_held": bars_held,
        "signal_atr": atr,
        "risk_points": risk,
        "gross_points": gross_points,
        "gross_r": gross_points / risk,
        "gross_return_pct": gross_points / entry * 100.0,
    }


def replay_symbol(info: SymbolInfo, raw_frame: pd.DataFrame,
                  engine_ids=None, config: ReplayConfig = ReplayConfig()) -> list[dict]:
    """Replay each engine causally over one symbol's completed 5m OHLCV history.

    Overlapping engine signals are intentionally retained for independent
    research. No portfolio-level concurrency or option-premium assumptions are
    applied here.
    """
    frame = _validate_frame(raw_frame)
    if (config.max_bars < 1 or config.stop_atr <= 0 or config.target_r <= 0
            or config.morning_stop_atr <= 0):
        raise ValueError("invalid replay risk configuration")
    selected = tuple(engine_ids or REPLAY_ENGINES)
    unknown = set(selected) - set(REPLAY_ENGINES)
    if unknown:
        raise ValueError(f"unknown engine IDs: {sorted(unknown)}")
    enriched = add_indicators(frame)
    trades = []
    one_per_day = {"G", "MORNING_V1"}
    signaled_days = {engine_id: set() for engine_id in selected}
    for pos in range(44, len(enriched) - 1):
        history = enriched.iloc[:pos + 1]
        features = compute_features(history, config.candle_minutes)
        if features is None:
            continue
        # Match the live scanner's ordinary (non-forced) signal window.
        if not (time(9, 20) <= features.bar_end.time() <= time(15, 0)):
            continue
        signal_day = frame.index[pos].date()
        for engine_id in selected:
            if engine_id in one_per_day and signal_day in signaled_days[engine_id]:
                continue
            strategy = REPLAY_ENGINES[engine_id]
            signal, _reason = strategy.evaluate(info, history, features, Ctx())
            if signal is None:
                continue
            if engine_id in one_per_day:
                # Mirror the live DB-backed daily signal cap even when the
                # next bar is missing and no replay trade can be filled.
                signaled_days[engine_id].add(signal_day)
            trade = _simulate_one(signal, frame, pos, info, engine_id, config)
            if trade is not None:
                trades.append(trade)
    return sorted(trades, key=lambda item: (item["signal_bar_ts"], item["engine"], item["symbol"]))


def summarize_replay(trades: list[dict]) -> dict:
    """Return per-engine count, win rate, expectancy, profit factor and drawdown."""
    grouped = defaultdict(list)
    for trade in trades:
        grouped[trade["engine"]].append(trade)
    report = {}
    for engine_id, rows in grouped.items():
        rows.sort(key=lambda item: (item["signal_bar_ts"], item["symbol"]))
        results = [float(row["gross_r"]) for row in rows]
        wins = [value for value in results if value > 0]
        losses = [value for value in results if value < 0]
        equity = peak = max_drawdown = 0.0
        for value in results:
            equity += value
            peak = max(peak, equity)
            max_drawdown = max(max_drawdown, peak - equity)
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        report[engine_id] = {
            "trades": len(rows),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate_pct": round(100.0 * len(wins) / len(rows), 2) if rows else 0.0,
            "expectancy_r": round(sum(results) / len(results), 4) if rows else 0.0,
            "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else (None if gross_profit == 0 else "inf"),
            "max_drawdown_r": round(max_drawdown, 4),
            "net_r": round(sum(results), 4),
        }
    return report
