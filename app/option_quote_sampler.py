"""Independent, bounded-interval sampler for Engine A and Hybrid option quotes.

This worker samples the latest Upstox WebSocket cache between five-minute scans.
It never creates, rejects, or modifies trading signals. Call sync_open_signals()
for each retained engine to refresh its open and recently closed signals.
"""
from __future__ import annotations

import copy
import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger("engine.option_quote_sampler")


class OptionQuoteSampler:
    def __init__(
        self,
        market_stream: Any,
        store: Any,
        interval_sec: float = 2.0,
        post_close_sec: float = 900.0,
        max_quote_age_sec: float = 20.0,
    ):
        self.market_stream = market_stream
        self.store = store
        self.interval_sec = max(0.5, float(interval_sec))
        self.post_close_sec = max(0.0, float(post_close_sec))
        self.max_quote_age_sec = max(1.0, float(max_quote_age_sec))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # signal_id -> immutable signal metadata + tracked instrument descriptors
        self._signals: dict[Any, dict[str, Any]] = {}
        self._last_sample: dict[tuple[Any, str], int] = {}
        self.samples_written = 0
        self.sample_errors = 0

    @staticmethod
    def _tracking(row: dict) -> dict:
        value = row.get("option_tracking") or {}
        if isinstance(value, str):
            import json
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                return {}
        return value if isinstance(value, dict) else {}

    def sync_open_signals(
        self, rows: list[dict], module: str | None = None, now: datetime | None = None
    ) -> None:
        """Refresh open signals; retain disappeared signals for a post-close window."""
        now = now or datetime.now(timezone.utc)
        seen = set()
        with self._lock:
            for row in rows:
                signal_id = row.get("id")
                if signal_id is None:
                    continue
                seen.add(signal_id)
                tracking = self._tracking(row)
                candidates = {}
                research = tracking.get("contract_research") or {}
                if isinstance(research, dict):
                    for label, state in research.items():
                        if isinstance(state, dict) and state.get("instrument_key"):
                            candidates[label] = {
                                "instrument_key": state["instrument_key"],
                                "candidate_status": state.get("status", "OBSERVATION_ONLY"),
                            }
                if not candidates:
                    key = tracking.get("instrument_key")
                    if key:
                        candidates["PRIMARY"] = {
                            "instrument_key": key,
                            "candidate_status": tracking.get("selection_status", "SELECTED"),
                        }
                self._signals[signal_id] = {
                    "signal_id": signal_id,
                    "module": row.get("module"),
                    "symbol": row.get("symbol"),
                    "side": row.get("side"),
                    "underlying_entry": row.get("entry"),
                    "candidates": candidates,
                    "last_seen_open": now,
                    "closed_at": None,
                }

            for signal_id, item in list(self._signals.items()):
                if module is not None and item.get("module") != module:
                    continue
                if signal_id not in seen and item["closed_at"] is None:
                    item["closed_at"] = now
                closed_at = item.get("closed_at")
                if closed_at is not None and (now - closed_at).total_seconds() > self.post_close_sec:
                    self._signals.pop(signal_id, None)
                    for key in [key for key in self._last_sample if key[0] == signal_id]:
                        self._last_sample.pop(key, None)

    def mark_signal_closed(self, row: dict, closed_at: datetime) -> None:
        """Retain one signal's selected contracts using its persisted exit-confirmation time."""
        signal_id = row.get("id")
        if signal_id is None or closed_at is None:
            return
        tracking = self._tracking(row)
        candidates = {}
        research = tracking.get("contract_research") or {}
        if isinstance(research, dict):
            for label, state in research.items():
                if isinstance(state, dict) and state.get("instrument_key"):
                    candidates[label] = {
                        "instrument_key": state["instrument_key"],
                        "candidate_status": state.get("status", "OBSERVATION_ONLY"),
                    }
        if not candidates:
            key = tracking.get("instrument_key")
            if key:
                candidates["PRIMARY"] = {
                    "instrument_key": key,
                    "candidate_status": tracking.get("selection_status", "SELECTED"),
                }
        if not candidates:
            return
        with self._lock:
            item = self._signals.get(signal_id)
            if item is None:
                item = {
                    "signal_id": signal_id,
                    "module": row.get("module"),
                    "symbol": row.get("symbol"),
                    "side": row.get("side"),
                    "underlying_entry": row.get("entry"),
                    "candidates": candidates,
                    "last_seen_open": closed_at,
                    "closed_at": closed_at,
                }
                self._signals[signal_id] = item
            else:
                item["module"] = row.get("module", item.get("module"))
                item["symbol"] = row.get("symbol", item.get("symbol"))
                item["side"] = row.get("side", item.get("side"))
                item["underlying_entry"] = row.get("entry", item.get("underlying_entry"))
                if candidates:
                    item["candidates"] = candidates
                item["closed_at"] = closed_at

    def sync_recently_closed_signals(
        self, rows: list[dict], now: datetime | None = None
    ) -> None:
        """Restore persisted recent closes after a process restart.

        Open-signal sync alone cannot recover signals that closed while the
        sampler process was down. The database close timestamp is authoritative.
        """
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        else:
            now = now.astimezone(timezone.utc)
        for row in rows or []:
            closed_at = row.get("closed_at")
            if isinstance(closed_at, str):
                try:
                    closed_at = datetime.fromisoformat(closed_at.replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    continue
            if not isinstance(closed_at, datetime):
                continue
            if closed_at.tzinfo is None:
                closed_at = closed_at.replace(tzinfo=timezone.utc)
            else:
                closed_at = closed_at.astimezone(timezone.utc)
            age = (now - closed_at).total_seconds()
            if 0 <= age <= self.post_close_sec:
                self.mark_signal_closed(row, closed_at)

    def sample_once(self, now: datetime | None = None) -> int:
        """Persist new feed observations with independent trade and book timestamps."""
        now = now or datetime.now(timezone.utc)
        with self._lock:
            work = [
                (copy.deepcopy(signal), label, candidate["instrument_key"],
                 candidate["candidate_status"])
                for signal in self._signals.values()
                for label, candidate in signal["candidates"].items()
            ]
        observations = []
        sample_marks = []
        for signal, label, instrument_key, candidate_status in work:
            try:
                raw = self.market_stream.quote(instrument_key)
                if not isinstance(raw, dict):
                    continue
                trade_stamp_ms = int(raw.get("exchange_ts_ms") or 0)
                received_stamp_ms = int(raw.get("received_at_ms") or 0)
                book_received_stamp_ms = int(raw.get("book_received_at_ms") or 0)
                if book_received_stamp_ms > received_stamp_ms:
                    book_received_stamp_ms = 0
                if received_stamp_ms <= 0:
                    continue
                age = now.timestamp() - received_stamp_ms / 1000.0
                # Receipt time measures freshness of the actual feed update.
                # Reject future receipt times and implausibly future trade times.
                if age < 0 or age > self.max_quote_age_sec:
                    continue
                if trade_stamp_ms > 0 and trade_stamp_ms > received_stamp_ms + 5000:
                    continue

                def positive_price(value):
                    try:
                        number = float(value)
                        return number if math.isfinite(number) and number > 0 else None
                    except (TypeError, ValueError, OverflowError):
                        return None

                def positive_quantity(value):
                    try:
                        number = float(value)
                        return int(number) if (
                            math.isfinite(number) and number >= 1 and number.is_integer()
                        ) else None
                    except (TypeError, ValueError, OverflowError):
                        return None

                bid = positive_price(raw.get("bid"))
                ask = positive_price(raw.get("ask"))
                bid_qty = positive_quantity(raw.get("bid_qty"))
                ask_qty = positive_quantity(raw.get("ask_qty"))
                last_price = positive_price(raw.get("ltp"))
                # An LTP is a trade observation only when its exchange
                # timestamp is itself fresh. A fresh book packet must not make
                # an old cached LTP look like a current trade.
                trade_age_sec = (
                    now.timestamp() - trade_stamp_ms / 1000.0
                    if trade_stamp_ms > 0 else None
                )
                has_fresh_trade = (
                    last_price is not None
                    and trade_age_sec is not None
                    and 0 <= trade_age_sec <= self.max_quote_age_sec
                )
                ltp = last_price if has_fresh_trade else None
                has_executable_book = (
                    book_received_stamp_ms > 0
                    and (
                        (bid is not None and bid_qty is not None)
                        or (ask is not None and ask_qty is not None)
                    )
                )
                if not has_fresh_trade and not has_executable_book:
                    continue

                sample_key = (signal["signal_id"], instrument_key)
                with self._lock:
                    if received_stamp_ms <= self._last_sample.get(sample_key, 0):
                        continue
                spread_pct = (
                    (ask - bid) / ((ask + bid) / 2.0) * 100.0
                    if bid is not None and ask is not None and ask >= bid else None
                )
                book_age_sec = (
                    now.timestamp() - book_received_stamp_ms / 1000.0
                    if book_received_stamp_ms > 0 else None
                )
                observations.append({
                    **{key: signal.get(key) for key in (
                        "signal_id", "module", "symbol", "side", "underlying_entry"
                    )},
                    "moneyness": label,
                    "candidate_status": candidate_status,
                    "instrument_key": instrument_key,
                    "quote_timestamp": datetime.fromtimestamp(
                        received_stamp_ms / 1000.0, tz=timezone.utc
                    ).isoformat(),
                    "book_received_at": (
                        datetime.fromtimestamp(
                            book_received_stamp_ms / 1000.0, tz=timezone.utc
                        ).isoformat() if book_received_stamp_ms > 0 else None
                    ),
                    "book_quote_age_sec": book_age_sec,
                    "exchange_trade_timestamp": (
                        datetime.fromtimestamp(
                            trade_stamp_ms / 1000.0, tz=timezone.utc
                        ).isoformat() if trade_stamp_ms > 0 else None
                    ),
                    "bid": bid,
                    "ask": ask,
                    "ltp": ltp,
                    "bid_qty": bid_qty,
                    "ask_qty": ask_qty,
                    "volume": raw.get("volume"),
                    "open_interest": raw.get("oi"),
                    "spread_pct": spread_pct,
                    "quote_age_sec": age,
                    "implied_volatility": raw.get("implied_volatility"),
                    "delta": raw.get("delta"),
                    "gamma": raw.get("gamma"),
                    "theta": raw.get("theta"),
                    "vega": raw.get("vega"),
                })
                sample_marks.append((sample_key, received_stamp_ms))
            except Exception:
                log.exception("option quote sampling failed for %s", instrument_key)
                with self._lock:
                    self.sample_errors += 1

        if not observations:
            return 0
        recorder = getattr(self.store, "add_option_quote_observations", None)
        if not callable(recorder):
            log.warning("option quote sampler store does not support quote observations")
            return 0
        try:
            inserted = int(recorder(observations) or 0)
            with self._lock:
                for sample_key, received_stamp_ms in sample_marks:
                    self._last_sample[sample_key] = max(
                        received_stamp_ms, self._last_sample.get(sample_key, 0)
                    )
                self.samples_written += inserted
            return inserted
        except Exception:
            log.exception("could not persist sampled option quotes")
            with self._lock:
                self.sample_errors += 1
            return 0

    def _run(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            self.sample_once()
            remaining = max(0.0, self.interval_sec - (time.monotonic() - started))
            self._stop.wait(remaining)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, name="engine-a-option-quote-sampler", daemon=True
            )
            self._thread.start()

    def stop(self, timeout_sec: float = 3.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(0.0, timeout_sec))

    def diagnostics(self) -> dict:
        with self._lock:
            return {
                "running": bool(self._thread and self._thread.is_alive()),
                "tracked_signals": len(self._signals),
                "tracked_contracts": sum(
                    len(item["candidates"]) for item in self._signals.values()
                ),
                "samples_written": self.samples_written,
                "sample_errors": self.sample_errors,
                "interval_sec": self.interval_sec,
                "post_close_sec": self.post_close_sec,
            }
