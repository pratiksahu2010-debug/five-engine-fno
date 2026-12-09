"""Clock loop: wakes at every 5-minute candle close (+ FETCH_DELAY_SEC) and runs the modules.

State is rebuilt from the API + Postgres on every start, so Render free-tier restarts and
sleep/wake cycles are harmless: a late wake-up only evaluates the newest closed candle and
stale signals (older than STALE_MAX_BARS) are suppressed rather than sent late.
"""
import logging
import threading
import time
from datetime import datetime, timedelta

from .config import ENGINE, IST, OPTION_LIQUIDITY_CHECKS, UPSTOX_TOKEN
from .engine import Engine, floor5

log = logging.getLogger("scheduler")


def _notify_auth_state(engine: Engine, now: datetime):
    missing = not UPSTOX_TOKEN
    rejected = bool(getattr(engine.client, "auth_failed", False))
    if not (missing or rejected):
        engine.auth_alerted_at = None
        return
    last = getattr(engine, "auth_alerted_at", None)
    if last is not None and now - last < timedelta(minutes=5):
        return
    reason = (
        "UPSTOX_ANALYTICS_TOKEN is missing (UPSTOX_ACCESS_TOKEN is supported as a legacy fallback)"
        if missing else
        "Upstox rejected the configured token; replace UPSTOX_ANALYTICS_TOKEN "
        "(or the legacy UPSTOX_ACCESS_TOKEN if that is the active source)"
    )
    message = (
        f"<b>⚠️ Upstox authentication problem</b>\n{reason}. "
        "Update the Render secret and restart the service. Scanner data may be unavailable; "
        "no broker orders are placed."
    )
    try:
        engine.notify(message, silent=False)
    except Exception:
        log.exception("could not send Upstox authentication alert")
    engine.auth_alerted_at = now
    log.error("Upstox authentication problem: %s", reason)


def _notify_option_quote_access(engine: Engine, now: datetime):
    """Warn when strict option-liquidity checks cannot access full market quotes."""
    if not OPTION_LIQUIDITY_CHECKS:
        return
    diagnostics = getattr(engine.client, "diagnostics", None)
    if not callable(diagnostics):
        return
    try:
        health = diagnostics()
    except Exception:
        log.exception("could not inspect optional Upstox quote endpoint state")
        return
    disabled = health.get("optional_data_disabled", []) if isinstance(health, dict) else []
    if "full_quotes" not in disabled:
        return
    alerts = getattr(engine, "last_heartbeat", None)
    if not isinstance(alerts, dict):
        return
    key = "alert:option_quote_access"
    last = alerts.get(key)
    if last is not None and now - last < timedelta(minutes=5):
        return
    message = (
        "<b>⚠️ Upstox option quotes unavailable</b>\n"
        "The full-quotes endpoint rejected the current token. The strict option-liquidity "
        "gate is enabled, so candidate CALL/PUT alerts will be suppressed until quote "
        "access is restored. Check the Upstox token's market-quote permissions. "
        "No broker orders are placed."
    )
    try:
        engine.notify(message)
    except Exception:
        log.exception("could not send Upstox option-quote access warning")
    alerts[key] = now
    log.error("Upstox full-quotes endpoint disabled while option liquidity checks are enabled")


def _next_due(now: datetime) -> datetime:
    return floor5(now) + timedelta(minutes=ENGINE.candle_min, seconds=ENGINE.fetch_delay_sec)


def loop(engine: Engine, stop: threading.Event):
    log.info("scheduler started")
    engine.scheduler_heartbeat_at = datetime.now(IST).isoformat(timespec="seconds")
    engine.scheduler_cycle_in_progress = False
    engine.scheduler_last_exception = ""
    last_run = None
    last_busy_log_at = None
    while not stop.is_set():
        now = datetime.now(IST)
        engine.scheduler_heartbeat_at = now.isoformat(timespec="seconds")
        _notify_auth_state(engine, now)
        _notify_option_quote_access(engine, now)
        try:
            engine.prewarm(now)
        except Exception:
            log.exception("pre-market history prewarm failed")
        try:
            engine.housekeeping(now)
        except Exception:
            log.exception("housekeeping failed")
        # candle that just closed and is past the fetch delay?
        bar_close = floor5(now)
        due = bar_close + timedelta(seconds=ENGINE.fetch_delay_sec)
        if now >= due and last_run != bar_close and now.weekday() < 5:
            # Preserve the existing late-wake policy: skip boundaries that are
            # already too old, rather than issuing stale signals after a long sleep.
            if now - due >= timedelta(minutes=ENGINE.candle_min):
                last_run = bar_close
            else:
                try:
                    engine.scheduler_cycle_in_progress = True
                    res = engine.run_boundary(now)
                    # A concurrent /force scan can hold the engine lock. Do not
                    # consume this candle boundary when run_boundary reports busy:
                    # retry on the next scheduler tick after the lock is released.
                    if isinstance(res, dict) and res.get("busy"):
                        # A busy result is not a scan. Keep this candle eligible for retry,
                        # but report why it is blocked instead of logging a misleading {}.
                        if (last_busy_log_at is None
                                or (now - last_busy_log_at).total_seconds() >= 30):
                            log.warning("cycle %s deferred: %s",
                                        bar_close.strftime("%H:%M"),
                                        res.get("busy_reason", "scanner_busy"))
                            last_busy_log_at = now
                    else:
                        last_run = bar_close
                        last_busy_log_at = None
                        engine.scheduler_last_exception = ""
                        log.info("cycle %s -> %s", bar_close.strftime("%H:%M"),
                                 {
                                     m: {
                                         "scope": d.get("scope"),
                                         "loaded": d.get("loaded"),
                                         "signals": d.get("signals"),
                                         "data_rejects": dict(d.get("data_rejects") or {}),
                                         "data_unavailable": dict(d.get("data_unavailable") or {}),
                                         "rejects": dict(d.get("rejects") or {}),
                                     }
                                     for m, d in res.items() if isinstance(d, dict)
                                 })
                except Exception as exc:
                    # Record failures for protected diagnostics and readiness.
                    # Consume this boundary once to avoid hammering provider APIs.
                    last_run = bar_close
                    engine.scheduler_last_exception = f"{type(exc).__name__}: {str(exc)[:160]}"
                    log.exception("run_boundary failed")
                finally:
                    engine.scheduler_cycle_in_progress = False
        stop.wait(2.0)
    if engine.market_stream is not None:
        engine.market_stream.stop()
    log.info("scheduler stopped")


def start(engine: Engine) -> threading.Event:
    stop = threading.Event()
    t = threading.Thread(target=loop, args=(engine, stop), name="scheduler", daemon=True)
    # Keep the worker handle alongside the existing stop Event so readiness
    # can detect an unexpectedly terminated scheduler without changing callers.
    stop.thread = t
    t.start()
    return stop
