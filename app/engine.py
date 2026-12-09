"""Two-engine scanner built on the legacy Upstox/Neon/Telegram infrastructure.

The scanner fetches one completed 5m OHLCV snapshot per underlying and evaluates
Engine A and Hybrid independently against that immutable snapshot.
The old Normal-only state machine is intentionally not imported or used.
"""
from __future__ import annotations

import logging
import copy
import threading
from collections import Counter
import time as _time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Optional

import pandas as pd

from . import config
from .common import Ctx, Signal, SymbolInfo
from .config import (
    ENGINE as ENGINE_CFG, IST, UPSTOX_STREAM_ENABLED, OPTION_MIN_DAYS,
    OPTION_PREMIUM_TRACKING,
)
from .indicators import add_indicators, candle_index_error, compute_features
from .market_stream import UpstoxMarketStream
from .option_quote_sampler import OptionQuoteSampler
from .options import (initial_option_tracking, snapshot_metrics, validate_option_liquidity,
                     stream_quote_snapshot, update_option_tracking)
from .scanner_lease import ScannerLease
from .signal_engines import ema_cross, hybrid
from .telegram import format_signal, send
from .tracker import LIVE_SESSION_END, measure_excursions, measure_target_times, simulate_with_exit_time
from .universe import Universe, build_universe, option_moneyness_candidates

log = logging.getLogger("engine")
OHLCV = ["open", "high", "low", "close", "volume"]
MODULES = {
    "A": ema_cross,
    "HYBRID": hybrid,
}
ENGINE_ENABLED = {
    "A": config.ENABLE_ENGINE_A,
    "HYBRID": config.ENABLE_HYBRID,
}
# These controls affect only their named engine; no engine is a gate for another.
ENGINE_COOLDOWN_BARS = {"A": 0, "HYBRID": 0}


def floor5(now: datetime) -> datetime:
    return now.replace(minute=now.minute - now.minute % ENGINE_CFG.candle_min,
                       second=0, microsecond=0)


def latest_eligible_bar(now: datetime) -> datetime:
    eligible_close = floor5(now - timedelta(seconds=ENGINE_CFG.fetch_delay_sec))
    return eligible_close - timedelta(minutes=ENGINE_CFG.candle_min)


def aggregate_minute_bars_to_5m(minute_bars: pd.DataFrame, expected: datetime) -> pd.DataFrame:
    """Aggregate provider-supplied 1m trade candles into completed 5m bars.

    Only actual returned minute candles are used; no missing minute is filled or
    synthesized. Only 5m buckets at or before the exact expected completed bar
    are returned, so the strategy still evaluates its original 5m timeframe.
    """
    if minute_bars is None or minute_bars.empty:
        return pd.DataFrame(columns=OHLCV)
    expected_start = pd.Timestamp(expected)
    expected_start = (
        expected_start.tz_localize(IST)
        if expected_start.tzinfo is None else expected_start.tz_convert(IST)
    )
    frame = minute_bars[OHLCV].sort_index().copy()
    index = pd.DatetimeIndex(frame.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    frame.index = index
    # Exclude the still-forming bucket and any future provider rows.
    frame = frame[frame.index < expected_start + pd.Timedelta(minutes=5)]
    if frame.empty:
        return pd.DataFrame(columns=OHLCV)
    buckets = frame.index.floor("5min")
    grouped = frame.groupby(buckets, sort=True)
    aggregated = pd.DataFrame({
        "open": grouped["open"].first(),
        "high": grouped["high"].max(),
        "low": grouped["low"].min(),
        "close": grouped["close"].last(),
        "volume": grouped["volume"].sum(),
    })
    aggregated.index.name = frame.index.name
    aggregated = aggregated[aggregated.index <= expected_start]
    return aggregated[OHLCV]


def _cooldown_active(bar_ts, last_signal_ts, bars: int) -> bool:
    if not last_signal_ts or bars <= 0:
        return False
    try:
        current = pd.Timestamp(bar_ts)
        previous = pd.Timestamp(last_signal_ts)
        current = current.tz_localize(IST) if current.tzinfo is None else current.tz_convert(IST)
        previous = previous.tz_localize(IST) if previous.tzinfo is None else previous.tz_convert(IST)
        return abs(current - previous) <= pd.Timedelta(minutes=ENGINE_CFG.candle_min * bars)
    except (TypeError, ValueError, OverflowError):
        return True


@dataclass
class SymbolState:
    info: SymbolInfo
    hist: Optional[pd.DataFrame] = None
    warm_day: Optional[date] = None
    warm_retry_at: Optional[datetime] = None
    disabled: str = ""
    err: str = ""


class Engine:
    def __init__(self, client, store, notify: Callable = send,
                 universe_builder: Callable = build_universe):
        self.client, self.store, self.notify = client, store, notify
        self.builder = universe_builder
        self.uni: Optional[Universe] = None
        self.states: dict[str, SymbolState] = {}
        self.diag: dict = {}
        self.closed_days: set = set()
        self.lock = threading.Lock()
        self.scanner_lease = ScannerLease(store)
        self.scanner_lease_standby = False
        self.started = datetime.now(IST)
        self.last_error = ""
        self.last_cycle_started_at = None
        self.last_cycle_completed_at = None
        self.last_successful_cycle_at = None
        self.last_cycle_error = ""
        self.last_cycle_result = {}
        self.last_cycle_busy_count = 0
        self.last_heartbeat = {}
        self.auth_alerted_at = None
        self.paused = False
        self.market_stream = None
        self.option_quote_sampler = None
        self._stream_keys: list[str] = []
        self._stream_keys_dirty = False
        self._last_outbox_poll_at = None
        self._prewarmed_day = None
        self._prewarm_retry_at = None
        self.scheduler_heartbeat_at = None
        self.scheduler_cycle_in_progress = False
        self.scheduler_last_exception = ""

    def ensure_universe(self, now: datetime):
        today = now.strftime("%Y-%m-%d")
        if self.uni and self.uni.built_on == today and getattr(self.uni, "ready", True):
            return
        if now.weekday() >= 5 or now.time() < time(7, 30):
            return
        uni = self.builder(now)
        self.uni = uni
        self.states = {item.symbol: SymbolState(item) for item in (uni.normal or [])}
        self._stream_keys = list(dict.fromkeys(item.key for item in (uni.normal or []) if item.key))
        if not getattr(uni, "ready", True):
            log.error("validated universe incomplete: %s", getattr(uni, "validation_errors", []))
        if not getattr(uni, "ready", True) or not UPSTOX_STREAM_ENABLED or not getattr(self.client, "_token", ""):
            if self.market_stream is not None:
                self.market_stream.stop()
                self.market_stream = None
        else:
            try:
                if self.market_stream is None:
                    self.market_stream = UpstoxMarketStream(self.client)
                    self.market_stream.start(self._stream_keys)
                else:
                    self.market_stream.set_keys(self._stream_keys)
            except Exception:
                log.exception("could not start supplementary Upstox V3 feed")
        if self.market_stream is not None:
            if self.option_quote_sampler is None:
                self.option_quote_sampler = OptionQuoteSampler(
                    self.market_stream, self.store,
                    interval_sec=getattr(config, "OPTION_QUOTE_SAMPLE_INTERVAL_SEC", 2.0),
                    post_close_sec=getattr(config, "OPTION_QUOTE_POST_CLOSE_SEC", 900.0),
                    max_quote_age_sec=config.OPTION_MAX_QUOTE_AGE_SEC,
                )
            self.option_quote_sampler.start()
        elif self.option_quote_sampler is not None:
            self.option_quote_sampler.stop()
            self.option_quote_sampler = None
        try:
            self.store.expire_old(now.date())
        except Exception:
            log.exception("could not expire previous-session signals")

    def prewarm(self, now: datetime):
        """Warm the validated universe before the open without running signal scans."""
        if now.weekday() >= 5 or not (ENGINE_CFG.prewarm_nse <= now.time() < time(9, 15)):
            return
        if self._prewarmed_day == now.date():
            return
        if self._prewarm_retry_at is not None and now < self._prewarm_retry_at:
            return
        try:
            self.ensure_universe(now)
        except Exception:
            self._prewarm_retry_at = now + timedelta(minutes=5)
            raise
        if self.uni is None or not getattr(self.uni, "ready", True):
            self._prewarm_retry_at = now + timedelta(minutes=5)
            return
        states = [state for state in self.states.values() if state.warm_day != now.date()]
        started = _time.monotonic()
        with ThreadPoolExecutor(max_workers=ENGINE_CFG.workers) as pool:
            futures = {pool.submit(self._warm, state, now): state for state in states}
            for future in as_completed(futures):
                state = futures[future]
                try:
                    future.result()
                except Exception as exc:
                    state.err = f"{type(exc).__name__}: {str(exc)[:120]}"
                    state.warm_retry_at = now + timedelta(minutes=5)
                    log.warning("prewarm failed for %s: %s", state.info.symbol, type(exc).__name__)
        self._prewarmed_day = now.date()
        self._prewarm_retry_at = None
        warmed = sum(state.warm_day == now.date() for state in self.states.values())
        log.info("prewarm complete: warmed=%d/%d duration=%.2fs",
                 warmed, len(self.states), _time.monotonic() - started)

    def _warm(self, state: SymbolState, now: datetime):
        from_date = now.date() - timedelta(days=14)
        to_date = now.date() - timedelta(days=1)
        hist = self.client.historical(state.info.key, from_date, to_date)
        hist = hist[OHLCV] if hist is not None and len(hist) else pd.DataFrame(columns=OHLCV)
        if len(hist):
            sessions = sorted(set(hist.index.date))[-ENGINE_CFG.warm_sessions:]
            hist = hist[pd.Index(hist.index.date).isin(sessions)]
            state.hist = hist
            state.warm_day = now.date()
            state.warm_retry_at = None
            state.err = ""
        else:
            state.warm_retry_at = now + timedelta(minutes=5)
            state.err = "historical warm-up returned no bars"

    def _load_one(self, state: SymbolState, now: datetime, expected: datetime):
        if state.disabled:
            return None
        state.err = ""
        if state.warm_day != now.date() and (
            state.warm_retry_at is None or now >= state.warm_retry_at
        ):
            try:
                self._warm(state, now)
            except Exception as exc:
                state.err = f"{type(exc).__name__}: {str(exc)[:120]}"
                state.warm_retry_at = now + timedelta(minutes=5)
                if getattr(self.client, "auth_failed", False):
                    raise
        if getattr(self.client, "auth_failed", False):
            raise RuntimeError("Upstox authentication failed")
        intraday = self.client.intraday(state.info.key, interval=ENGINE_CFG.candle_min)
        # The intraday endpoint can briefly return an older snapshot for an
        # otherwise valid instrument. Retry only that symbol, and only when
        # the completed candle expected for this scan is absent. This does not
        # relax freshness: stale data remains rejected after the bounded retry.
        retry_passes = max(0, int(ENGINE_CFG.retry_passes))
        for retry_index in range(retry_passes):
            eligible = (
                intraday[intraday.index <= expected]
                if intraday is not None and not intraday.empty
                else None
            )
            if eligible is not None and not eligible.empty and eligible.index[-1] == expected:
                break
            _time.sleep(0.15)
            try:
                retried = self.client.intraday(
                    state.info.key, interval=ENGINE_CFG.candle_min,
                )
            except Exception as exc:
                log.warning(
                    "intraday stale-data retry failed for %s (%d/%d): %s",
                    state.info.symbol, retry_index + 1, retry_passes,
                    type(exc).__name__,
                )
                break
            if retried is not None and not retried.empty:
                if intraday is None or intraday.empty or retried.index.max() > intraday.index.max():
                    intraday = retried
            elif intraday is None:
                intraday = retried
        intraday = (
            intraday[OHLCV] if intraday is not None and not intraday.empty
            else pd.DataFrame(columns=OHLCV)
        )
        intraday = intraday[intraday.index <= expected]
        intraday_is_fresh = not intraday.empty and intraday.index[-1] == expected
        historical_fallback_detail = ""
        if not intraday_is_fresh and (intraday is None or intraday.empty):
            # Some derivatives can have no 5m response while the 1m endpoint
            # still exposes their actual trades. Aggregate only provider-returned
            # 1m candles for this exact completed 5m window; never synthesize data.
            try:
                minute_bars = self.client.intraday(
                    state.info.key, interval=1,
                )
                aggregated = aggregate_minute_bars_to_5m(minute_bars, expected)
                if not aggregated.empty:
                    intraday = pd.concat([intraday, aggregated]).sort_index()
                    intraday = intraday[~intraday.index.duplicated(keep="last")]
                    intraday_is_fresh = intraday.index[-1] == expected
                    if intraday_is_fresh:
                        historical_fallback_detail = "intraday_1m_aggregated"
                else:
                    historical_fallback_detail = "intraday_1m_empty"
            except Exception as exc:
                if getattr(self.client, "auth_failed", False):
                    raise
                historical_fallback_detail = (
                    f"intraday_1m_fallback_error={type(exc).__name__}"
                )
        if not intraday_is_fresh:
            # Some valid derivative instruments can return an empty intraday
            # snapshot while the same-day historical V3 route has candles.
            # Try that route only for the affected symbol and accept it only
            # when it contains the exact expected completed bar.
            try:
                # Request a bounded two-calendar-day window rather than a
                # zero-length same-day range. Some provider backends return an
                # empty result for the latter even while the current session is
                # available. Only the exact expected completed bar is accepted.
                same_day = self.client.historical(
                    state.info.key,
                    from_date=now.date() - timedelta(days=1),
                    to_date=now.date(),
                    interval=ENGINE_CFG.candle_min,
                )
                if same_day is not None and not same_day.empty:
                    same_day = same_day[OHLCV]
                    same_day = same_day[same_day.index <= expected]
                    if not same_day.empty and same_day.index[-1] == expected:
                        intraday = same_day
                        intraday_is_fresh = True
                    else:
                        fallback_latest = (
                            str(same_day.index[-1]) if not same_day.empty else "none"
                        )
                        historical_fallback_detail = "; ".join(filter(None, (
                            historical_fallback_detail,
                            f"historical_today_fallback_stale latest={fallback_latest}",
                        )))
                else:
                    historical_fallback_detail = "; ".join(filter(None, (
                        historical_fallback_detail,
                        "historical_today_fallback_empty",
                    )))
            except Exception as exc:
                if getattr(self.client, "auth_failed", False):
                    raise
                historical_fallback_detail = "; ".join(filter(None, (
                    historical_fallback_detail,
                    f"historical_today_fallback_error={type(exc).__name__}",
                )))

        if state.info.symbol == "NIFTYFPI":
            intraday_latest = str(intraday.index[-1]) if not intraday.empty else "none"
            log.info(
                "candle freshness diagnostic symbol=%s instrument_key=%s expected=%s "
                "intraday_latest=%s historical_fallback=%s accepted=%s",
                state.info.symbol, state.info.key, expected, intraday_latest,
                historical_fallback_detail or "not_used", intraday_is_fresh,
            )
        if intraday_is_fresh:
            state.err = ""
        elif intraday.empty:
            state.err = "intraday_empty_after_retry"
            if historical_fallback_detail:
                state.err += f"; {historical_fallback_detail}"
        else:
            state.err = (
                f"intraday_stale_after_retry latest={intraday.index[-1]} "
                f"expected={expected}"
            )
            if historical_fallback_detail:
                state.err += f"; {historical_fallback_detail}"
        parts = [part for part in (state.hist, intraday) if part is not None and len(part)]
        if not parts:
            return pd.DataFrame(columns=OHLCV)
        frame = pd.concat(parts)
        frame = frame[~frame.index.duplicated(keep="last")].sort_index()
        return frame.tail(ENGINE_CFG.max_bars_kept)

    def _load_many(self, now: datetime, expected: datetime):
        result = {}
        states = list(self.states.values())
        with ThreadPoolExecutor(max_workers=ENGINE_CFG.workers) as pool:
            futures = {pool.submit(self._load_one, state, now, expected): state for state in states}
            for future in as_completed(futures):
                state = futures[future]
                try:
                    frame = future.result()
                    result[state.info.symbol] = frame
                    if (frame is None or frame.empty) and not state.err:
                        state.err = "no_candles_returned"
                except Exception as exc:
                    state.err = f"{type(exc).__name__}: {str(exc)[:120]}"
                    result[state.info.symbol] = None
        return result

    def _option_for(self, sig: Signal, now: datetime, diag: Optional[dict] = None):
        """Select only ATM/one-ITM contracts; observe one OTM contract separately."""
        if not self.uni or not sig.info:
            if diag is not None:
                diag.setdefault("option_rejects", Counter())["universe_or_symbol_info_missing"] += 1
            return None
        underlying = sig.info.underlying or sig.info.symbol
        candidates_by_type = option_moneyness_candidates(
            self.uni, underlying, sig.entry, sig.side, now,
        )
        primary = [
            (label, candidates_by_type.get(label))
            for label in ("ATM", "ITM")
            if candidates_by_type.get(label) is not None
        ]
        otm = candidates_by_type.get("OTM")
        if not primary:
            if diag is not None:
                diag.setdefault("option_rejects", Counter())["no_atm_or_itm_contract"] += 1
            return None

        quote_candidates = [rec for _label, rec in primary]
        if otm is not None:
            quote_candidates.append(otm)
        quotes = {}
        quote_error = None
        if config.OPTION_MARKET_SNAPSHOT or config.OPTION_LIQUIDITY_CHECKS or OPTION_PREMIUM_TRACKING:
            try:
                quotes = self.client.full_quotes([item.key for item in quote_candidates]) or {}
            except Exception as exc:
                quote_error = type(exc).__name__
                log.warning("option quote batch failed for %s: %s", sig.symbol, quote_error)
                if diag is not None:
                    diag.setdefault("option_rejects", Counter())["quote_api_error"] += 1

        def metrics_for(candidate):
            raw = quotes.get(candidate.key)
            if raw is None:
                raw = next((value for value in quotes.values()
                            if isinstance(value, dict)
                            and value.get("instrument_token") == candidate.key), None)
            return snapshot_metrics(raw) if isinstance(raw, dict) else {}

        valid = []
        metrics_by_key = {}
        liquidity_rejects = Counter()
        for label, candidate in primary:
            metrics = metrics_for(candidate)
            metrics_by_key[candidate.key] = metrics
            ok, _reason = validate_option_liquidity(
                metrics, config.OPTION_MIN_VOLUME, config.OPTION_MIN_OI,
                config.OPTION_MAX_SPREAD_PCT, config.OPTION_MAX_QUOTE_AGE_SEC,
            )
            if not ok:
                liquidity_rejects[_reason] += 1
            if ok:
                valid.append((
                    float(metrics.get("spread_pct", 999.0)),
                    -int(metrics.get("volume") or 0),
                    -int(metrics.get("oi") or 0),
                    abs(float(candidate.strike) - float(sig.entry)),
                    0 if label == "ATM" else 1,
                    label, candidate,
                ))

        if valid:
            selected_row = min(valid, key=lambda item: item[:5])
            selected_label, selected = selected_row[5], selected_row[6]
            status = "LIQUIDITY_VERIFIED"
        else:
            if config.OPTION_LIQUIDITY_CHECKS:
                if diag is not None:
                    if liquidity_rejects:
                        diag.setdefault("option_rejects", Counter()).update(liquidity_rejects)
                    elif quote_error:
                        diag.setdefault("option_rejects", Counter())["quote_api_error_no_usable_quotes"] += 1
                    else:
                        diag.setdefault("option_rejects", Counter())["no_usable_option_quotes"] += 1
                return None
            selected_label, selected = primary[0]
            if diag is not None:
                diag.setdefault("option_rejects", Counter())["liquidity_unverified_fallback"] += 1
            status = "ATM_FALLBACK_UNVERIFIED" if selected_label == "ATM" else "ITM_FALLBACK_UNVERIFIED"

        metrics = metrics_by_key.get(selected.key, {})
        contract_candidates = {}
        for label, candidate in candidates_by_type.items():
            if candidate is None:
                continue
            candidate_metrics = metrics_by_key.get(candidate.key)
            if candidate_metrics is None:
                candidate_metrics = metrics_for(candidate)
            contract_candidates[label] = {
                "status": "SELECTED" if candidate.key == selected.key else "OBSERVATION_ONLY",
                "instrument_key": candidate.key,
                "tsym": candidate.tsym,
                "strike": candidate.strike,
                "expiry": candidate.expiry.isoformat(),
                "lot_size": int(candidate.lot or 0),
                **candidate_metrics,
            }
        otm_research = contract_candidates.get("OTM")

        return {
            "tsym": selected.tsym, "lot": selected.lot, "strike": selected.strike,
            "expiry": selected.expiry.isoformat(), "_key": selected.key,
            "selection_status": status,
            "moneyness": selected_label,
            "atm_reference": "FUTURES_PROXY" if sig.info.is_index else "CASH_SPOT",
            "otm_research": otm_research,
            "contract_candidates": contract_candidates,
            **metrics,
        }

    def _persist_and_notify(self, sig: Signal, now: datetime, diag: dict) -> bool:
        # Signal.side is the canonical string direction ("LONG" | "SHORT").
        # Compare explicit direction values; never compare strings with integers.
        direction = str(getattr(sig, "side", "")).strip().upper()
        if direction in ("LONG", "BUY", "CALL", "CE", "1", "+1"):
            side_key = "call"
        elif direction in ("SHORT", "SELL", "PUT", "PE", "-1"):
            side_key = "put"
        else:
            diag.setdefault("system_errors", Counter())["invalid_signal_direction"] += 1
            log.error("refusing signal with invalid direction module=%s symbol=%s side=%r",
                      getattr(sig, "module", "?"), getattr(sig, "symbol", "?"),
                      getattr(sig, "side", None))
            return False
        diag.setdefault("qualified_direction", Counter())[side_key] += 1
        sig.option = self._option_for(sig, now, diag)
        if sig.option is None:
            diag["rejects"]["option_unavailable"] += 1
            diag.setdefault("option_rejects", Counter())["contract_selection_failed"] += 1
            return False
        diag.setdefault("option_selected", Counter())[side_key] += 1
        option_keys_to_add = [sig.option.get("_key")]
        contract_candidates = sig.option.get("contract_candidates") or {}
        if isinstance(contract_candidates, dict):
            option_keys_to_add.extend(
                candidate.get("instrument_key")
                for candidate in contract_candidates.values()
                if isinstance(candidate, dict)
            )
        else:
            otm_observation = sig.option.get("otm_research")
            if isinstance(otm_observation, dict):
                option_keys_to_add.append(otm_observation.get("instrument_key"))
        option_keys_to_add = list(dict.fromkeys(key for key in option_keys_to_add if key))
        if option_keys_to_add and self.market_stream is not None:
            missing_keys = [key for key in option_keys_to_add if key not in self._stream_keys]
            if missing_keys:
                base_keys = [item.key for item in (self.uni.normal if self.uni else []) if item.key]
                base_set = set(base_keys)
                option_keys = [item for item in self._stream_keys if item not in base_set]
                option_keys.extend(missing_keys)
                self._stream_keys = list(dict.fromkeys(base_keys + option_keys[-1000:]))
                try:
                    self.market_stream.set_keys(self._stream_keys)
                except Exception:
                    log.exception("could not subscribe selected/research option quotes for %s", sig.symbol)
        details = {
            "engine_id": sig.module,
            "engine_version": getattr(MODULES.get(sig.module), "ENGINE_VERSION", "1.0.0"),
            "trigger": sig.trigger,
            "reasons": list(sig.reasons),
            "indicator_snapshot": dict(getattr(sig, "indicator_snapshot", {}) or {}),
            "option": {key: value for key, value in sig.option.items() if not key.startswith("_")},
        }
        text = format_signal(sig)
        details["telegram_text"] = text
        if OPTION_PREMIUM_TRACKING:
            option_tracking = initial_option_tracking(
                sig.option.get("_key", ""), sig.option,
                config.OPTION_MAX_QUOTE_AGE_SEC,
                config.OPTION_EST_ROUND_TRIP_FEE_PCT,
                config.OPTION_EST_SLIPPAGE_BPS_PER_SIDE,
            )
        else:
            option_tracking = {"instrument_key": sig.option.get("_key", ""), "tracking_status": "DISABLED"}
        option_tracking["selection_status"] = sig.option.get("selection_status")
        option_tracking["atm_reference"] = sig.option.get("atm_reference")
        option_tracking["primary_moneyness"] = sig.option.get("moneyness")
        option_tracking["lot_size"] = int(sig.option.get("lot") or 0)
        candidate_tracking = {}
        for label, candidate in (sig.option.get("contract_candidates") or {}).items():
            if not isinstance(candidate, dict) or not candidate.get("instrument_key"):
                continue
            if OPTION_PREMIUM_TRACKING:
                candidate_state = initial_option_tracking(
                    candidate["instrument_key"], candidate,
                    config.OPTION_MAX_QUOTE_AGE_SEC,
                    config.OPTION_EST_ROUND_TRIP_FEE_PCT,
                    config.OPTION_EST_SLIPPAGE_BPS_PER_SIDE,
                )
            else:
                candidate_state = {
                    "instrument_key": candidate["instrument_key"],
                    "tracking_status": "DISABLED",
                }
            candidate_state.update({
                "moneyness": label,
                "status": "SELECTED" if candidate.get("status") == "SELECTED" else "OBSERVATION_ONLY",
                "tsym": candidate.get("tsym"),
                "strike": candidate.get("strike"),
                "expiry": candidate.get("expiry"),
                "lot_size": int(candidate.get("lot_size") or 0),
            })
            candidate_tracking[label] = candidate_state
        if candidate_tracking:
            option_tracking["contract_research"] = candidate_tracking
        otm = sig.option.get("otm_research")
        if isinstance(otm, dict) and otm.get("instrument_key"):
            if OPTION_PREMIUM_TRACKING:
                option_tracking["otm_research"] = initial_option_tracking(
                    otm["instrument_key"], otm,
                    config.OPTION_MAX_QUOTE_AGE_SEC,
                    config.OPTION_EST_ROUND_TRIP_FEE_PCT,
                    config.OPTION_EST_SLIPPAGE_BPS_PER_SIDE,
                )
            else:
                option_tracking["otm_research"] = {
                    "instrument_key": otm["instrument_key"],
                    "tracking_status": "DISABLED",
                }
            option_tracking["otm_research"]["status"] = "OBSERVATION_ONLY"
        row = {
            "module": sig.module, "symbol": sig.symbol, "side": sig.side,
            "bar_ts": sig.bar_ts.to_pydatetime() if hasattr(sig.bar_ts, "to_pydatetime") else sig.bar_ts,
            "trade_day": now.date(), "entry": sig.entry, "sl": sig.sl,
            "tp1": sig.tp1, "tp2": sig.tp2, "score": sig.score,
            "trig": sig.trigger, "details": details,
            "option_tracking": option_tracking,
        }
        try:
            signal_id = self.store.add_signal(row)
        except Exception:
            diag["rejects"]["signal_storage_error"] += 1
            log.exception("signal persistence failed for %s/%s", sig.module, sig.symbol)
            return False
        if signal_id is None:
            diag["rejects"]["duplicate"] += 1
            return False
        try:
            delivered = bool(self.notify(text, signal_id=signal_id))
            self.store.mark_notification(signal_id, delivered, None if delivered else "Telegram delivery failed")
        except Exception as exc:
            self.store.mark_notification(signal_id, False, str(exc))
            log.exception("Telegram delivery failed for signal id=%s", signal_id)
        diag["signals"] += 1
        return True

    def _ensure_option_stream_keys(self, rows: list[dict]):
        """Restore option subscriptions for persisted open A/Hybrid signals after restart."""
        if self.market_stream is None or not rows:
            return
        option_keys = []
        for row in rows:
            tracking = row.get("option_tracking") or {}
            if isinstance(tracking, str):
                try:
                    import json
                    tracking = json.loads(tracking)
                except (TypeError, ValueError):
                    tracking = {}
            if not isinstance(tracking, dict):
                continue
            primary = tracking.get("instrument_key")
            if primary:
                option_keys.append(primary)
            research = tracking.get("contract_research") or {}
            if isinstance(research, dict):
                option_keys.extend(
                    state.get("instrument_key")
                    for state in research.values()
                    if isinstance(state, dict) and state.get("instrument_key")
                )
            otm = tracking.get("otm_research") or {}
            if isinstance(otm, dict) and otm.get("instrument_key"):
                option_keys.append(otm["instrument_key"])
        option_keys = list(dict.fromkeys(key for key in option_keys if key))
        if not option_keys:
            return
        base_keys = [item.key for item in (self.uni.normal if self.uni else []) if item.key]
        base_set = set(base_keys)
        existing_options = [key for key in self._stream_keys if key not in base_set]
        combined = list(dict.fromkeys(base_keys + existing_options + option_keys))
        combined = base_keys + combined[len(base_keys):][-1000:]
        if combined == self._stream_keys:
            return
        try:
            self.market_stream.set_keys(combined)
            self._stream_keys = combined
        except Exception:
            log.exception("could not restore option quote subscriptions for open signals")

    def _track_open(self, module: str, symbol: str, frame: pd.DataFrame, now: datetime,
                    diag: dict, rows: Optional[list] = None):
        if rows is None:
            try:
                rows = self.store.open_signals(now.date(), module, symbol)
            except Exception:
                log.exception("could not read open signals for %s/%s", module, symbol)
                return []
        active_rows = []
        for row in rows:
            status, rr, exit_confirmation_time = simulate_with_exit_time(row, frame, LIVE_SESSION_END)
            try:
                mfe, mae, bars, _ = measure_excursions(row, frame, LIVE_SESSION_END)
                self.store.update_excursions(row["id"], mfe, mae, bars)
                tp1_bars, tp2_bars = measure_target_times(row, frame, LIVE_SESSION_END)
                self.store.update_target_times(row["id"], tp1_bars, tp2_bars)
                if status != row["status"]:
                    self.store.update_outcome(row["id"], status, rr, closed_at=exit_confirmation_time)
                    if (status not in ("OPEN", "TP1") and exit_confirmation_time is not None
                            and self.option_quote_sampler is not None
                            and module in ("A", "HYBRID")):
                        self.option_quote_sampler.mark_signal_closed(row, exit_confirmation_time)
                # TP1 is a partial exit, not a fully closed trade. Keep it in
                # the active set until breakeven, TP2, SL, or EOD completes it.
                if status in ("OPEN", "TP1"):
                    active_rows.append(row)
            except Exception:
                diag.setdefault("tracking_errors", Counter())["outcome_tracking_error"] += 1
                log.exception("outcome tracking write failed for signal id=%s", row.get("id"))
                # A tracking failure must fail closed: do not stack a new A alert
                # on top of a signal whose actual state could not be confirmed.
                active_rows.append(row)
        return active_rows

    def _track_option_quotes(self, rows: list[dict], diag: dict):
        """Track selected and OTM-observation premiums independently; neither gates signals."""
        if not OPTION_PREMIUM_TRACKING or not rows:
            return
        keyed = []
        tracking_by_id = {}
        for row in rows:
            tracking = row.get("option_tracking") or {}
            if isinstance(tracking, str):
                try:
                    import json
                    tracking = json.loads(tracking)
                except Exception:
                    tracking = {}
            tracking_by_id[row["id"]] = tracking
            primary_key = tracking.get("instrument_key")
            if primary_key:
                keyed.append((row, primary_key, tracking, "primary", None))
            candidate_tracking = tracking.get("contract_research") or {}
            if isinstance(candidate_tracking, dict):
                for label, candidate_state in candidate_tracking.items():
                    if isinstance(candidate_state, dict) and candidate_state.get("instrument_key"):
                        keyed.append((row, candidate_state["instrument_key"], candidate_state,
                                      "contract_research", label))
            otm_tracking = tracking.get("otm_research") or {}
            if not candidate_tracking and isinstance(otm_tracking, dict) and otm_tracking.get("instrument_key"):
                keyed.append((row, otm_tracking["instrument_key"], otm_tracking, "otm_research", None))
        if not keyed:
            return

        snapshots = {}
        if self.market_stream is not None:
            for _row, key, _tracking, _slot, _label in keyed:
                try:
                    raw = stream_quote_snapshot(self.market_stream.quote(key))
                    if raw:
                        snapshots[key] = raw
                except Exception:
                    log.debug("stream option quote unavailable for %s", key)
        rest_keys = []
        for _row, key, _tracking, _slot, _label in keyed:
            raw = snapshots.get(key)
            metrics = snapshot_metrics(raw) if raw else {}
            age = metrics.get("quote_age_sec")
            if age is None or age > config.OPTION_MAX_QUOTE_AGE_SEC:
                if key not in rest_keys:
                    rest_keys.append(key)
        if rest_keys:
            try:
                rest = self.client.full_quotes(rest_keys) or {}
                for key in rest_keys:
                    raw = rest.get(key)
                    if raw is None:
                        raw = next((value for value in rest.values()
                                    if isinstance(value, dict)
                                    and value.get("instrument_token") == key), None)
                    if raw is not None:
                        snapshots[key] = raw
            except Exception as exc:
                log.warning("option premium tracking REST fallback failed: %s", type(exc).__name__)

        updates = {}
        observations = []
        for row, key, old_slot, slot, label in keyed:
            raw = snapshots.get(key)
            if raw is None:
                continue
            metrics = snapshot_metrics(raw)
            quote_timestamp = metrics.get("quote_timestamp")
            try:
                numeric_timestamp = float(quote_timestamp)
                if numeric_timestamp > 1e11:
                    numeric_timestamp /= 1000.0
                quote_timestamp = datetime.fromtimestamp(numeric_timestamp, tz=timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError, OSError):
                pass
            if quote_timestamp is not None and metrics.get("quote_age_sec") is not None:
                observations.append({
                    "signal_id": row["id"], "module": row.get("module"),
                    "symbol": row.get("symbol"), "side": row.get("side"),
                    "underlying_entry": row.get("entry"),
                    "moneyness": label or ("OTM" if slot == "otm_research" else "PRIMARY"),
                    "candidate_status": old_slot.get("status", "OBSERVATION_ONLY"),
                    "instrument_key": key, "quote_timestamp": quote_timestamp,
                    # REST snapshots do not expose the local receive time.
                    # Record observation time separately from exchange time.
                    "quote_received_at": datetime.now(timezone.utc).isoformat(),
                    "exchange_trade_timestamp": metrics.get("exchange_trade_timestamp"),
                    "bid": metrics.get("bid"), "ask": metrics.get("ask"), "ltp": metrics.get("ltp"),
                    "bid_qty": metrics.get("bid_qty"), "ask_qty": metrics.get("ask_qty"),
                    "volume": metrics.get("volume"), "open_interest": metrics.get("oi"),
                    "spread_pct": metrics.get("spread_pct"), "quote_age_sec": metrics.get("quote_age_sec"),
                    "implied_volatility": metrics.get("implied_volatility"),
                    "delta": metrics.get("delta"), "gamma": metrics.get("gamma"),
                    "theta": metrics.get("theta"), "vega": metrics.get("vega"),
                })
            root = updates.setdefault(row["id"], copy.deepcopy(tracking_by_id[row["id"]]))
            if slot == "primary":
                updated = update_option_tracking(root, metrics, config.OPTION_MAX_QUOTE_AGE_SEC)
                if updated != root:
                    root.clear()
                    root.update(updated)
            elif slot == "contract_research":
                research = root.get("contract_research") or {}
                old_nested = research.get(label) or old_slot
                updated_nested = update_option_tracking(
                    old_nested, metrics, config.OPTION_MAX_QUOTE_AGE_SEC,
                )
                updated_nested["status"] = old_nested.get("status", "OBSERVATION_ONLY")
                updated_nested["moneyness"] = label
                research[label] = updated_nested
                root["contract_research"] = research
            else:
                old_nested = root.get("otm_research") or old_slot
                updated_nested = update_option_tracking(
                    old_nested, metrics, config.OPTION_MAX_QUOTE_AGE_SEC,
                )
                updated_nested["status"] = "OBSERVATION_ONLY"
                root["otm_research"] = updated_nested

        if observations:
            recorder = getattr(self.store, "add_option_quote_observations", None)
            if callable(recorder):
                try:
                    recorder(observations)
                except Exception:
                    tracking_errors = diag.setdefault("tracking_errors", Counter())
                    tracking_errors["option_quote_observation_storage_error"] += 1
                    log.exception("could not persist timestamped option quote observations")
            else:
                log.debug("option quote tape unavailable on this store; skipping research observations")

        for row in rows:
            updated = updates.get(row.get("id"))
            if updated is None or updated == (row.get("option_tracking") or {}):
                continue
            try:
                self.store.update_option_tracking(row["id"], updated)
            except Exception:
                diag.setdefault("tracking_errors", Counter())["option_tracking_storage_error"] += 1
                log.exception("could not persist option premium metrics for signal id=%s", row.get("id"))

    def _deliver_pending(self, diag: dict):
        try:
            pending = self.store.pending_notifications(50)
        except Exception:
            log.exception("could not read Telegram outbox")
            return
        for item in pending:
            # The scanner lease is also the cross-instance outbox delivery lock.
            # If ownership is lost, stop claiming/sending work immediately.
            if self.scanner_lease.lost:
                log.error("scanner lease lost; stopping Telegram outbox delivery")
                break
            try:
                ok = bool(self.notify(item["text"], signal_id=item["id"]))
                self.store.mark_notification(item["id"], ok, None if ok else "Telegram delivery failed")
                if not ok:
                    diag.setdefault("delivery_errors", Counter())["telegram_retry_failed"] += 1
            except Exception as exc:
                self.store.mark_notification(item["id"], False, str(exc))
                diag.setdefault("delivery_errors", Counter())["telegram_retry_failed"] += 1

    def run_boundary(self, now: datetime, only: Optional[str] = None, force: bool = False) -> dict:
        if not self.lock.acquire(blocking=False):
            self.last_cycle_busy_count += 1
            return {"busy": True, "busy_reason": "engine_lock_busy"}
        if not self.scanner_lease.acquire():
            self.scanner_lease_standby = bool(self.scanner_lease.contended)
            self.last_cycle_busy_count += 1
            self.lock.release()
            return {"busy": True, "busy_reason": "scanner_lease_held_by_another_instance"}
        self.scanner_lease_standby = False
        self.last_cycle_started_at = datetime.now(IST).isoformat(timespec="seconds")
        started = _time.monotonic()
        output = {}
        try:
            self.scanner_lease.start_heartbeat()
            if not force and (now.weekday() >= 5 or now.time() < time(7, 30)
                              or floor5(now).time() < time(9, 20)
                              or floor5(now).time() > time(15, 20)):
                if now.weekday() < 5 and time(7, 30) <= now.time() < time(9, 20):
                    self.ensure_universe(now)
                return {"session": {"scope": "idle", "signals": 0}}
            self.ensure_universe(now)
            if self.uni is None or not getattr(self.uni, "ready", True):
                return {"universe": {"scope": "universe_incomplete", "signals": 0,
                                     "errors": list(getattr(self.uni, "validation_errors", [])) if self.uni else []}}
            expected = latest_eligible_bar(now)
            fetch_started = _time.monotonic()
            data = self._load_many(now, expected)
            fetch_seconds = round(_time.monotonic() - fetch_started, 3)
            prepared = {}
            data_rejects = Counter()
            data_unavailable = {}
            for symbol, frame in data.items():
                state = self.states.get(symbol)
                reason = None
                detail = ""
                if frame is None:
                    reason = "data_fetch_error" if state and state.err else "data_unavailable"
                    detail = (state.err[:160] if state and state.err else "")
                elif frame.empty:
                    reason = "no_candles"
                    detail = (state.err[:160] if state and state.err else "")
                elif len(frame) < 45:
                    reason = "insufficient_history"
                    detail = f"bars={len(frame)} required=45"
                elif frame.index[-1] != expected:
                    reason = "latest_bar_mismatch"
                    detail = f"latest={frame.index[-1]} expected={expected}"
                    if state and state.err:
                        detail = f"{detail}; source={state.err}"
                else:
                    sequence_error = candle_index_error(
                        frame.index, ENGINE_CFG.candle_min, required_window=45,
                    )
                    if sequence_error:
                        reason = sequence_error
                        detail = f"latest 45-bar sequence rejected: {sequence_error}"
                    else:
                        try:
                            enriched = add_indicators(frame)
                            features = compute_features(enriched, ENGINE_CFG.candle_min)
                        except Exception as exc:
                            reason = "indicator_error"
                            detail = f"{type(exc).__name__}: {str(exc)[:120]}"
                            log.exception("indicator preparation failed for %s", symbol)
                        else:
                            if features is not None:
                                prepared[symbol] = (enriched, features)
                            else:
                                reason = "invalid_features"
                                detail = "latest 45-bar window failed feature validation"
                if reason:
                    data_rejects[reason] += 1
                    data_unavailable[symbol] = {"reason": reason, "detail": detail}
            for module_id, strategy in MODULES.items():
                if only and only not in ("all", module_id):
                    continue
                diag = {
                    "module": module_id, "scope": "full", "at": now.isoformat(),
                    "symbols": len(self.states), "loaded": len(prepared), "fresh": len(prepared),
                    "data_rejects": dict(data_rejects),
                    "data_unavailable": dict(data_unavailable),
                    "signals": 0, "rejects": {}, "tracking_errors": {},
                    "system_errors": {}, "delivery_errors": {},
                    "errors": [], "fetch_seconds": fetch_seconds,
                    "evaluate_seconds": 0.0, "dispatch_seconds": 0.0,
                }
                diag["rejects"] = Counter()
                diag["tracking_errors"] = Counter()
                diag["system_errors"] = Counter()
                diag["delivery_errors"] = Counter()
                self.diag[module_id] = diag
                if not ENGINE_ENABLED.get(module_id, False):
                    diag["scope"] = "disabled"
                    output[module_id] = diag
                    continue
                open_rows_loaded = True
                try:
                    open_rows = self.store.open_signals(now.date(), module_id)
                except Exception:
                    log.exception("could not batch-load open signals for engine %s", module_id)
                    open_rows = []
                    open_rows_loaded = False
                # Restore option instrument subscriptions after process restarts,
                # then sync each engine's independent post-close quote lifecycle.
                if open_rows_loaded and module_id in ("A", "HYBRID"):
                    self._ensure_option_stream_keys(open_rows)
                # A failed database read is not evidence that tracked signals
                # closed. Do not advance the sampler's post-close lifecycle.
                if (open_rows_loaded and self.option_quote_sampler is not None
                        and module_id in ("A", "HYBRID")):
                    self.option_quote_sampler.sync_open_signals(
                        open_rows, module=module_id, now=now
                    )
                    # Recover signals closed during a process restart so their
                    # post-close executable option bid can still be sampled.
                    recent_loader = getattr(self.store, "recently_closed_signals", None)
                    if callable(recent_loader):
                        try:
                            recent_closed = recent_loader(
                                now.date(), module_id,
                                since=now - timedelta(
                                    seconds=self.option_quote_sampler.post_close_sec
                                ),
                            )
                            self.option_quote_sampler.sync_recently_closed_signals(
                                recent_closed, now=now
                            )
                        except Exception:
                            diag.setdefault("tracking_errors", Counter())["recent_closed_quote_restore_failed"] += 1
                            log.exception(
                                "could not restore recent closed option signals for engine %s",
                                module_id,
                            )
                open_by_symbol = {}
                for open_row in open_rows:
                    open_by_symbol.setdefault(open_row.get("symbol", ""), []).append(open_row)
                # If the open-signal read fails, the scanner cannot prove that
                # a symbol has no active Engine A trade. Fail closed rather than
                # creating a potentially overlapping alert.
                if module_id == "A" and not open_rows_loaded:
                    diag["scope"] = "open_signals_unavailable"
                    diag.setdefault("system_errors", Counter())["open_signals_read_failed"] += max(1, len(prepared))
                    output[module_id] = diag
                    continue
                evaluate_started = _time.monotonic()
                diag["directional_candidates"] = Counter()
                diag["qualified_direction"] = Counter()
                diag["option_selected"] = Counter()
                diag["option_rejects"] = Counter()
                module_open_rows = []
                for symbol, (frame, features) in prepared.items():
                    state = self.states[symbol]
                    active_rows = self._track_open(
                        module_id, symbol, frame, now, diag, open_by_symbol.get(symbol, [])
                    ) or []
                    module_open_rows.extend(active_rows)
                    if self.scanner_lease.lost:
                        diag.setdefault("system_errors", Counter())["scanner_lease_lost"] += 1
                        break
                    if self.paused and not force:
                        diag["scope"] = "paused"
                        diag["rejects"]["paused"] += 1
                        continue
                    # Engine A allows only one unfinished trade per underlying.
                    # OPEN and TP1 both remain active; do not stack fresh alerts.
                    if module_id == "A" and active_rows:
                        diag["rejects"]["active_a_trade"] += 1
                        continue
                    cooldown = ENGINE_COOLDOWN_BARS.get(module_id, 0)
                    if cooldown and _cooldown_active(features.bar_ts, self.store.last_signal_ts(module_id, symbol), cooldown):
                        diag["rejects"]["cooldown"] += 1
                        continue
                    if not force and not (time(9, 20) <= features.bar_end.time() <= time(15, 0)):
                        diag["rejects"]["entry_window_closed"] += 1
                        continue
                    # Count directional setups before strategy filters so CALL/PUT
                    # silence can be separated from missing market data and rule rejects.
                    ema9 = getattr(features, "ema9", None)
                    ema21 = getattr(features, "ema21", None)
                    close = getattr(features, "close", None)
                    vwap = getattr(features, "vwap", None)
                    if all(value is not None for value in (ema9, ema21, close, vwap)):
                        if ema9 > ema21 and close > vwap:
                            diag["directional_candidates"]["call"] += 1
                        elif ema9 < ema21 and close < vwap:
                            diag["directional_candidates"]["put"] += 1
                    try:
                        signal, reason = strategy.evaluate(state.info, frame, features, Ctx(ignore_time=force))
                    except Exception as exc:
                        diag.setdefault("system_errors", Counter())["evaluation_error"] += 1
                        diag["errors"].append(f"{symbol}:{type(exc).__name__}:{str(exc)[:100]}")
                        log.exception("engine %s evaluation failed for %s", module_id, symbol)
                        continue
                    if signal is None:
                        diag["rejects"][reason or "not_qualified"] += 1
                        continue
                    self._persist_and_notify(signal, now, diag)
                self._track_option_quotes(module_open_rows, diag)
                # Closed signals are marked individually by _track_open with
                # their persisted candle-confirmation timestamp. Do not sync
                # this partial per-symbol list as a complete open-signal snapshot.
                diag["evaluate_seconds"] = round(_time.monotonic() - evaluate_started, 3)
                diag["duration_seconds"] = round(_time.monotonic() - started, 3)
                output[module_id] = diag
            if config.ENTRY_TRAINING_ENABLED:
                try:
                    from .entry_training import observe_completed_bars
                    training_data = {symbol: frame for symbol, (frame, _features) in prepared.items()}
                    training_updates = observe_completed_bars(
                        self.store, now.date(), training_data, through_ts=expected,
                    )
                    log.info("entry-training observations updated=%s", training_updates)
                except Exception:
                    # Research observation is best-effort and never blocks live signal dispatch.
                    log.exception("entry-training observation failed; live engine cycle remains valid")
            self._deliver_pending({"rejects": Counter()})
            self.last_cycle_result = {
                module: {
                    key: (
                        dict(value) if key in (
                            "rejects", "data_rejects", "data_unavailable",
                            "tracking_errors", "system_errors", "delivery_errors",
                            "directional_candidates", "qualified_direction",
                            "option_selected", "option_rejects",
                        ) else value
                    )
                    for key, value in diag.items()
                    if key in (
                        "scope", "symbols", "loaded", "fresh", "signals",
                        "data_rejects", "data_unavailable", "rejects",
                        "tracking_errors", "system_errors", "delivery_errors",
                        "directional_candidates", "qualified_direction",
                        "option_selected", "option_rejects",
                        "duration_seconds", "fetch_seconds", "evaluate_seconds",
                    )
                }
                for module, diag in output.items() if isinstance(diag, dict)
            }
            total_expected = len(self.states)
            fresh = len(prepared)
            if total_expected and fresh == total_expected:
                self.last_successful_cycle_at = datetime.now(IST).isoformat(timespec="seconds")
                self.last_cycle_error = ""
            else:
                self.last_cycle_error = f"scan_incomplete:fresh={fresh}/{total_expected}"
            return output
        except Exception as exc:
            self.last_cycle_error = f"{type(exc).__name__}: {str(exc)[:240]}"
            self.last_error = self.last_cycle_error
            log.exception("two-engine scan failed")
            raise
        finally:
            self.last_cycle_completed_at = datetime.now(IST).isoformat(timespec="seconds")
            self.scanner_lease.release()
            self.lock.release()

    def housekeeping(self, now: datetime):
        # Poll the durable outbox at a bounded cadence; scheduler wakes every 2 seconds.
        # Use the same local lock + PostgreSQL scanner lease as run_boundary so a
        # rolling deployment cannot have two instances deliver the same pending row.
        poll_interval = 30 if time(9, 0) <= now.time() <= time(16, 0) else 120
        if self._last_outbox_poll_at is not None:
            if now - self._last_outbox_poll_at < timedelta(seconds=poll_interval):
                return
        if not self.lock.acquire(blocking=False):
            return
        lease_acquired = False
        try:
            if not self.scanner_lease.acquire():
                self.scanner_lease_standby = bool(self.scanner_lease.contended)
                return
            lease_acquired = True
            self.scanner_lease_standby = False
            self.scanner_lease.start_heartbeat()
            self._last_outbox_poll_at = now
            self._deliver_pending({"rejects": Counter()})
        finally:
            if lease_acquired:
                self.scanner_lease.release()
            self.lock.release()

    def heartbeat_text(self, module: str, diag: dict) -> str:
        return (f"<b>{module} scanner</b> · {diag.get('loaded', 0)}/"
                f"{diag.get('symbols', 0)} loaded · {diag.get('signals', 0)} signals")

    def eod_text(self, day: date, tag: str) -> str:
        rows = [row for row in self.store.stats(day) if row.get("module") in MODULES]
        if not rows:
            return f"📊 <b>EOD {tag.upper()}: no five-engine signals today</b>"
        order = {module: index for index, module in enumerate(MODULES)}
        rows.sort(key=lambda row: order.get(row.get("module"), 999))
        lines = [f"📊 <b>Five-engine EOD {tag.upper()} · {day:%d %b}</b>"]
        for row in rows:
            closed = int(row.get("closed") or 0)
            wins = int(row.get("wins") or 0)
            win_rate = f"{100 * wins / closed:.0f}%" if closed else "n/a"
            lines.append(
                f"<b>{row['module']}: {row.get('n', 0)} signals · closed {closed} · "
                f"win {win_rate} · net {float(row.get('sum_r') or 0):+.1f}R</b>"
            )
        return "\n".join(lines)

    def status(self) -> dict:
        return {
            "started_at": self.started.isoformat(timespec="seconds"),
            "store": getattr(self.store, "kind", "unknown"),
            "auth_failed": bool(getattr(self.client, "auth_failed", False)),
            "api_budget": self.client.budget.usage() if hasattr(self.client, "budget") else {},
            "last_cycle_started_at": self.last_cycle_started_at,
            "last_cycle_completed_at": self.last_cycle_completed_at,
            "last_successful_cycle_at": self.last_successful_cycle_at,
            "last_cycle_error": self.last_cycle_error,
            "last_cycle_result": self.last_cycle_result,
            "scanner_lease_standby": self.scanner_lease_standby,
            "scanner_lease_lost": self.scanner_lease.lost,
            "universe": {
                "ready": bool(self.uni and getattr(self.uni, "ready", False)),
                "configured": len(getattr(self.uni, "configured_symbols", []) or []) if self.uni else 0,
                "validated": len(self.uni.normal) if self.uni else 0,
            },
            "engines": {key: {"enabled": ENGINE_ENABLED.get(key, False),
                              "version": getattr(module, "ENGINE_VERSION", "1.0.0")}
                        for key, module in MODULES.items()},
            "diagnostics": self.diag,
        }

    def diag_json(self) -> dict:
        return {
            "last_cycle_result": self.last_cycle_result,
            "last_cycle_error": self.last_cycle_error,
            "scheduler": {
                "heartbeat_at": getattr(self, "scheduler_heartbeat_at", None),
                "cycle_in_progress": bool(getattr(self, "scheduler_cycle_in_progress", False)),
                "last_exception": getattr(self, "scheduler_last_exception", "") or None,
            },
            "scanner_lease_standby": self.scanner_lease_standby,
            "scanner_lease_lost": self.scanner_lease.lost,
            "engines": self.diag,
            "upstox": self.client.diagnostics() if hasattr(self.client, "diagnostics") else {},
            "market_stream": (
                self.market_stream.diagnostics()
                if self.market_stream is not None
                else {
                    "enabled": bool(UPSTOX_STREAM_ENABLED),
                    "started": False,
                    "reason": (
                        "disabled" if not UPSTOX_STREAM_ENABLED
                        else "not_started_universe_or_token_unavailable"
                    ),
                }
            ),
            "option_quote_sampler": (
                self.option_quote_sampler.diagnostics()
                if self.option_quote_sampler is not None
                else {"running": False, "reason": "market_stream_unavailable"}
            ),
        }
