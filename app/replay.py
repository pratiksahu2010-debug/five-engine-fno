"""Causal offline replay for the retained A and Hybrid signal engines.

This is research-only. It never places orders and reports underlying-price R,
not option-premium P&L. Engine A levels are anchored to the completed signal
bar close, matching live alerts and tracker outcomes; subsequent bars determine
whether those fixed levels are reached.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import time

import numpy as np
import pandas as pd

from .config import IST
from .common import Ctx, SymbolInfo
from .indicators import Features
from .indicators import add_indicators
from .signal_engines import ema_cross, hybrid
from .signal_engines.base import directional_round
from .tracker import LIVE_SESSION_END

REPLAY_ENGINES = {
    "A": ema_cross,
    "HYBRID": hybrid,
}
_ORIGINAL_REPLAY_ENGINES = dict(REPLAY_ENGINES)


@dataclass(frozen=True)
class ReplayConfig:
    stop_atr: float = 1.2
    target_r: float = 1.5
    # Deprecated compatibility field: live exits are not bar-count limited.
    max_bars: int = 12
    # Deprecated compatibility field; the authoritative cutoff is LIVE_SESSION_END.
    session_end: time = LIVE_SESSION_END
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
    if not np.isfinite(values).all():
        raise ValueError("historical OHLCV contains missing or non-finite values")
    if ((out["volume"] < 0).any() or (out["high"] < out["low"]).any()
            or (out["high"] < out[["open", "close"]].max(axis=1)).any()
            or (out["low"] > out[["open", "close"]].min(axis=1)).any()):
        raise ValueError("historical OHLCV contains impossible bars")
    return out


def _add_replay_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Precompute shared indicators and time-of-day relative volume."""
    enriched = add_indicators(frame)
    slot = enriched.index.hour * 60 + enriched.index.minute
    same_slot = enriched["volume"].groupby(slot).transform(
        lambda values: values.shift(1).rolling(5, min_periods=3).mean()
    )
    fallback = enriched["volume"].shift(1).rolling(20, min_periods=1).mean()
    baseline = same_slot.where(same_slot.notna() & (same_slot > 0), fallback)
    enriched["rvol"] = (
        enriched["volume"] / baseline.replace(0, np.nan)
    ).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return enriched


def _features_at(enriched: pd.DataFrame, pos: int, candle_minutes: int = 5):
    """O(1) feature extraction after one vectorized indicator pass."""
    if pos < 44:
        return None
    window = enriched.iloc[pos - 44:pos + 1]
    required = ("open", "high", "low", "close", "volume")
    ohlcv = window.loc[:, required].to_numpy(dtype=float)
    if not np.isfinite(ohlcv).all():
        return None
    op, hi, lo, cl, vol = ohlcv.T
    if ((vol < 0).any() or (hi < lo).any()
            or (hi < np.maximum(op, cl)).any()
            or (lo > np.minimum(op, cl)).any()):
        return None
    row = enriched.iloc[pos]
    needed = [row.ema9, row.ema21, row.vwap, row.rsi, row.adx,
              row.pdi, row.mdi, row.atr, row.close, row.rvol]
    if any(pd.isna(value) or not np.isfinite(float(value)) for value in needed):
        return None
    if (row.atr <= 0 or row.close <= 0 or not 0 <= row.rsi <= 100
            or not 0 <= row.adx <= 100 or row.pdi < 0 or row.mdi < 0):
        return None
    slope_ref = float(enriched["ema21"].iloc[pos - 3])
    rsi_prev = float(enriched["rsi"].iloc[pos - 1])
    adx_prev2 = float(enriched["adx"].iloc[pos - 2])
    if not all(np.isfinite(value) for value in (slope_ref, rsi_prev, adx_prev2)):
        return None
    diff = (enriched["ema9"].iloc[pos - 20:pos + 1]
            - enriched["ema21"].iloc[pos - 20:pos + 1]).to_numpy(dtype=float)
    signs = np.sign(diff)
    flips = np.nonzero(np.diff(signs) != 0)[0]
    n_cross = int(len(flips))
    cross_age = int((len(signs) - 1) - (flips[-1] + 1)) if n_cross else None
    rng = float(row.high - row.low)
    body = abs(float(row.close - row.open))
    return Features(
        bar_ts=enriched.index[pos],
        bar_end=enriched.index[pos] + pd.Timedelta(minutes=candle_minutes),
        open=float(row.open), high=float(row.high), low=float(row.low), close=float(row.close),
        volume=float(row.volume), ema9=float(row.ema9), ema21=float(row.ema21),
        ema21_slope=float(row.ema21 - slope_ref), vwap=float(row.vwap),
        rsi=float(row.rsi), rsi_prev=rsi_prev, adx=float(row.adx),
        adx_prev2=adx_prev2, adx_max10=float(enriched["adx"].iloc[pos - 9:pos + 1].max()),
        pdi=float(row.pdi), mdi=float(row.mdi), atr=float(row.atr),
        atr_pct=float(row.atr / row.close * 100), rvol=float(row.rvol),
        crosses20=n_cross, cross_age=cross_age,
        body_frac=(body / rng) if rng > 0 else 0.0,
        close_pos=(float(row.close - row.low) / rng) if rng > 0 else 0.5,
        range_atr=(rng / float(row.atr)) if rng > 0 else 0.0,
    )


def _fresh_cross_candidate(pos: int, side: int, signs, dates) -> bool:
    for age in range(3):
        at = pos - age
        if at <= 0:
            continue
        before, after = signs[at - 1], signs[at]
        crossed = (before <= 0 and after > 0) if side > 0 else (before >= 0 and after < 0)
        if crossed and dates[at - 1] == dates[at] == dates[pos]:
            return True
    return False


def _candidate_context(enriched: pd.DataFrame):
    """Precompute EMA-cross masks used by both retained strategies."""
    dates = np.asarray([stamp.date() for stamp in enriched.index], dtype=object)
    diff = (enriched["ema9"] - enriched["ema21"]).to_numpy(dtype=float)
    return dates, np.sign(diff)


def _candidate_engines(pos: int, context) -> set[str]:
    dates, signs = context
    if (_fresh_cross_candidate(pos, 1, signs, dates)
            or _fresh_cross_candidate(pos, -1, signs, dates)):
        return {"A", "HYBRID"}
    return set()


def _candidate_positions(context, frame_length: int) -> np.ndarray:
    """Return bars that can pass the causal fresh-cross prefilter."""
    dates, signs = context
    crossed_up = (signs[1:] > 0) & (signs[:-1] <= 0) & (dates[1:] == dates[:-1])
    crossed_down = (signs[1:] < 0) & (signs[:-1] >= 0) & (dates[1:] == dates[:-1])
    crossed = np.zeros(frame_length, dtype=bool)
    crossed[1:] = crossed_up | crossed_down
    candidate = crossed.copy()
    candidate[1:] |= crossed[:-1] & (dates[1:] == dates[:-1])
    candidate[2:] |= crossed[:-2] & (dates[2:] == dates[:-2])
    positions = np.flatnonzero(candidate)
    return positions[(positions >= 44) & (positions < frame_length - 1)]


def _simulate_one(signal, frame: pd.DataFrame, signal_pos: int,
                  info: SymbolInfo, engine_id: str, config: ReplayConfig) -> dict | None:
    """Simulate the same close-based levels used by live outcome tracking.

    Engine A alerts are built from the completed signal candle close. The replay
    therefore uses those exact entry/SL/TP levels and begins monitoring on the
    following candle, matching tracker.simulate(). Lightweight test strategies
    without levels retain the legacy next-open fallback.
    """
    entry_pos = signal_pos + 1
    if entry_pos >= len(frame):
        return None
    signal_ts = frame.index[signal_pos]
    entry_ts = frame.index[entry_pos]
    if (entry_ts.date() != signal_ts.date()
            or entry_ts - signal_ts != pd.Timedelta(minutes=config.candle_minutes)):
        return None

    side = 1 if signal.side == "LONG" else -1
    # Both retained engines use the same live tracker cutoff.
    session_end = LIVE_SESSION_END
    has_live_levels = all(
        hasattr(signal, name) and getattr(signal, name) is not None
        for name in ("entry", "sl", "tp1", "tp2")
    )
    if has_live_levels:
        entry = float(signal.entry)
        stop = float(signal.sl)
        target1 = float(signal.tp1)
        target2 = float(signal.tp2)
    else:
        entry = float(frame["open"].iloc[entry_pos])
        atr = float(signal.atr)
        if not math.isfinite(entry) or entry <= 0 or not math.isfinite(atr) or atr <= 0:
            return None
        stop = directional_round(
            entry - side * config.stop_atr * atr, info.tick,
            "down" if side > 0 else "up",
        )
        risk_for_fallback = abs(entry - stop)
        if not math.isfinite(risk_for_fallback) or risk_for_fallback <= 0:
            return None
        target1 = directional_round(
            entry + side * config.target_r * risk_for_fallback, info.tick,
            "up" if side > 0 else "down",
        )
        target2 = entry + side * 2.0 * risk_for_fallback

    risk = abs(entry - stop)
    if (not all(math.isfinite(value) for value in (entry, stop, target1, target2, risk))
            or entry <= 0 or risk <= 0
            or (side > 0 and not stop < entry < target1 < target2)
            or (side < 0 and not stop > entry > target1 > target2)):
        return None
    r1, r2 = abs(target1 - entry) / risk, abs(target2 - entry) / risk
    # Live A and Hybrid remain active until a strategy exit or session close.
    # Do not apply an artificial replay-only bar-count timeout.
    last_pos = len(frame) - 1
    exit_price = None
    exit_ts = None
    exit_reason = None
    bars_held = 0
    stage = "OPEN"
    realized_r = 0.0

    for pos in range(entry_pos, last_pos + 1):
        ts = frame.index[pos]
        if ts.date() != signal_ts.date():
            break
        bar_end = ts + pd.Timedelta(minutes=config.candle_minutes)
        if bar_end.time() > session_end:
            break
        bar = frame.iloc[pos]
        op, hi, lo, close = (float(bar[key]) for key in ("open", "high", "low", "close"))
        bars_held += 1
        hit_stop = lo <= stop if side > 0 else hi >= stop
        if stage == "TP1":
            hit_stop = lo <= entry if side > 0 else hi >= entry
        hit_tp1 = (hi >= target1 if side > 0 else lo <= target1) if stage == "OPEN" else False
        hit_tp2 = hi >= target2 if side > 0 else lo <= target2

        # Stop-first resolution is deliberately conservative when OHLC cannot
        # reveal whether a stop or target was touched first within the candle.
        if hit_stop:
            exit_price = (
                min(op, stop) if side > 0 else max(op, stop)
            ) if stage == "OPEN" else (
                min(op, entry) if side > 0 else max(op, entry)
            )
            exit_ts, exit_reason = ts, "SL" if stage == "OPEN" else "TP1_BE"
            if stage == "TP1":
                # Half was booked at TP1; price the remaining half at the
                # opening gap if it crossed breakeven, otherwise at entry.
                realized_r = 0.5 * r1 + 0.5 * side * (exit_price - entry) / risk
            else:
                # A gap through the initial stop is filled at the open.
                realized_r = side * (exit_price - entry) / risk
            break

        if stage == "OPEN" and hit_tp1:
            realized_r = 0.5 * r1
            stage = "TP1"
            # If TP1 and the breakeven stop are both touched in this bar,
            # resolve conservatively as breakeven for the remaining half.
            hit_be = lo <= entry if side > 0 else hi >= entry
            if hit_be:
                exit_price, exit_ts, exit_reason = entry, ts, "TP1_BE"
                break
            if hit_tp2:
                realized_r += 0.5 * r2
                exit_price, exit_ts, exit_reason = target2, ts, "TP2"
                break
        elif stage == "TP1" and hit_tp2:
            realized_r += 0.5 * r2
            exit_price, exit_ts, exit_reason = target2, ts, "TP2"
            break

        if bar_end.time() >= session_end:
            exit_price = close
            exit_ts = ts
            exit_reason = "EOD"
            if stage == "OPEN":
                realized_r = side * (close - entry) / risk
            else:
                realized_r += 0.5 * side * (close - entry) / risk
            break

    if exit_price is None or exit_ts is None:
        return None
    # Report a position-weighted equivalent so points/percent agree with R
    # when TP1 books half and the remainder is managed independently.
    gross_points = realized_r * risk
    if not has_live_levels:
        realized_r = side * (exit_price - entry) / risk
        gross_points = side * (exit_price - entry)
    return {
        "engine": engine_id, "symbol": info.symbol, "side": signal.side,
        "signal_bar_ts": signal_ts.isoformat(), "entry_bar_ts": entry_ts.isoformat(),
        "entry": entry, "stop": stop, "target": target1, "target2": target2,
        "exit_bar_ts": exit_ts.isoformat(),
        "exit_confirmation_ts": (pd.Timestamp(exit_ts) + pd.Timedelta(minutes=config.candle_minutes)).isoformat(),
        "exit": exit_price, "exit_reason": exit_reason, "bars_held": bars_held,
        "signal_atr": float(signal.atr), "risk_points": risk, "gross_points": gross_points,
        "gross_r": realized_r, "gross_return_pct": gross_points / entry * 100.0,
    }

def replay_symbol(info: SymbolInfo, raw_frame: pd.DataFrame,
                  engine_ids=None, config: ReplayConfig = ReplayConfig(),
                  prefilter: bool = True) -> list[dict]:
    """Replay each retained engine causally over completed 5m OHLCV history."""
    frame = _validate_frame(raw_frame)
    if config.max_bars < 1 or config.stop_atr <= 0 or config.target_r <= 0:
        raise ValueError("invalid replay risk configuration")
    selected = tuple(engine_ids or REPLAY_ENGINES)
    unknown = set(selected) - set(REPLAY_ENGINES)
    if unknown:
        raise ValueError(f"unknown engine IDs: {sorted(unknown)}")
    enriched = _add_replay_features(frame)
    candidate_context = (
        _candidate_context(enriched)
        if prefilter and {"ema9", "ema21"}.issubset(enriched.columns) else None
    )
    trades = []
    # Engine A permits one live signal per underlying at a time. This mirrors
    # the live scanner guard and prevents overlapping A trades from inflating replay.
    a_active_until = None
    positions = (
        _candidate_positions(candidate_context, len(enriched))
        if candidate_context is not None else range(44, len(enriched) - 1)
    )
    for pos in positions:
        bar_end = enriched.index[pos] + pd.Timedelta(minutes=config.candle_minutes)
        if not (time(9, 20) <= bar_end.time() <= time(15, 0)):
            continue
        candidates = (
            _candidate_engines(pos, candidate_context)
            if candidate_context is not None else set(selected)
        )
        features = _features_at(enriched, pos, config.candle_minutes)
        if features is None:
            continue
        history = None
        for engine_id in selected:
            if (engine_id == "A" and a_active_until is not None
                    and enriched.index[pos] < a_active_until):
                continue
            strategy = REPLAY_ENGINES[engine_id]
            if (candidate_context is not None
                    and strategy is _ORIGINAL_REPLAY_ENGINES.get(engine_id)
                    and engine_id not in candidates):
                continue
            if history is None:
                # Engine A's only history-dependent check is a fresh EMA cross
                # within the current/previous two bars. Pass exactly that causal
                # four-bar window instead of copying the entire session history
                # for every candidate. Other engines retain their full history.
                history = (
                    enriched.iloc[max(0, pos - 3):pos + 1]
                    if engine_id == "A" else enriched.iloc[:pos + 1]
                )
            signal, _reason = strategy.evaluate(info, history, features, Ctx())
            if signal is None:
                continue
            trade = _simulate_one(signal, frame, pos, info, engine_id, config)
            if trade is not None:
                trades.append(trade)
                if engine_id == "A":
                    a_active_until = pd.Timestamp(trade["exit_bar_ts"])
            elif engine_id == "A":
                # The live tracker still considers a no-exit signal OPEN.
                # Block further same-underlying entries for the rest of this
                # session instead of silently permitting an overlap.
                signal_day = enriched.index[pos].date()
                same_day = np.flatnonzero(
                    np.asarray([stamp.date() for stamp in enriched.index], dtype=object) == signal_day
                )
                if len(same_day):
                    a_active_until = enriched.index[int(same_day[-1])]
    return sorted(trades, key=lambda item: (item["signal_bar_ts"], item["engine"], item["symbol"]))


def _summarize_rows(rows: list[dict]) -> dict:
    """Summarize one homogeneous engine/side group in underlying-price R."""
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
    return {
        "trades": len(rows), "wins": len(wins), "losses": len(losses),
        "win_rate_pct": round(100.0 * len(wins) / len(rows), 2) if rows else 0.0,
        "expectancy_r": round(sum(results) / len(results), 4) if rows else 0.0,
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else (None if gross_profit == 0 else "inf"),
        "max_drawdown_r": round(max_drawdown, 4),
        "net_r": round(sum(results), 4),
    }


def summarize_replay(trades: list[dict]) -> dict:
    """Report engine totals plus separate LONG/CALL and SHORT/PUT-side proxies.

    These are underlying-price R statistics, not option-premium returns.
    """
    grouped = defaultdict(list)
    by_side = defaultdict(list)
    for trade in trades:
        grouped[trade["engine"]].append(trade)
        by_side[(trade["engine"], trade["side"])].append(trade)
    report = {}
    for engine_id, rows in grouped.items():
        rows.sort(key=lambda item: (item["signal_bar_ts"], item["symbol"]))
        engine_report = _summarize_rows(rows)
        engine_report["by_side"] = {}
        for side in ("LONG", "SHORT"):
            side_rows = sorted(
                by_side.get((engine_id, side), []),
                key=lambda item: (item["signal_bar_ts"], item["symbol"]),
            )
            if side_rows:
                engine_report["by_side"][side] = _summarize_rows(side_rows)
        report[engine_id] = engine_report
    return report
