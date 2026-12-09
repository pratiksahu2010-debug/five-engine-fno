from datetime import datetime, timedelta
from collections import Counter
from types import SimpleNamespace

import pandas as pd

import app.engine as engine_module
from app.common import SymbolInfo


class FakeStore:
    def open_signals(self, day, module=None, symbol=None):
        return []


class FakeLease:
    lost = False
    contended = False

    def acquire(self):
        return True

    def start_heartbeat(self):
        return None

    def release(self):
        return None


def test_engine_dispatches_only_a_and_hybrid(monkeypatch):
    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "FNO", tick=0.05)
    engine.states = {"RELIANCE": engine_module.SymbolState(info)}
    engine.uni = SimpleNamespace(ready=True)
    engine.scanner_lease = FakeLease()
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    expected = engine_module.latest_eligible_bar(now)
    index = pd.date_range(end=expected, periods=45, freq="5min")
    frame = pd.DataFrame({"open":100.0,"high":101.0,"low":99.0,"close":100.0,"volume":1000.0}, index=index)
    features = SimpleNamespace(bar_ts=expected, bar_end=expected + timedelta(minutes=5))
    monkeypatch.setattr(engine, "ensure_universe", lambda _now: None)
    monkeypatch.setattr(engine, "_load_many", lambda _now, _expected: {"RELIANCE": frame})
    monkeypatch.setattr(engine_module, "add_indicators", lambda value: value)
    monkeypatch.setattr(engine_module, "compute_features", lambda _frame, _minimum: features)
    monkeypatch.setattr(engine, "_track_open", lambda *args: [])
    monkeypatch.setattr(engine, "_track_option_quotes", lambda *args: None)
    monkeypatch.setattr(engine, "_deliver_pending", lambda *args: None)
    monkeypatch.setattr(engine_module.config, "ENTRY_TRAINING_ENABLED", False)
    called = []
    for module_id, strategy in engine_module.MODULES.items():
        monkeypatch.setitem(engine_module.ENGINE_ENABLED, module_id, module_id == "HYBRID")
        def evaluate(_info, _frame, _features, _ctx, selected=module_id):
            called.append(selected)
            return None, "fixture_reject"
        monkeypatch.setattr(strategy, "evaluate", evaluate)
    result = engine.run_boundary(now)
    assert set(engine_module.MODULES) == {"A", "HYBRID"}
    assert called == ["HYBRID"]
    assert result["A"]["scope"] == "disabled"
    assert result["HYBRID"]["rejects"]["fixture_reject"] == 1
    assert engine.last_cycle_result["HYBRID"]["rejects"] == {"fixture_reject": 1}
    assert engine.last_cycle_result["A"]["rejects"] == {}
    assert engine.last_cycle_error == ""



def test_engine_a_fails_closed_when_open_signal_state_is_unavailable(monkeypatch):
    class BrokenStore:
        def open_signals(self, day, module=None, symbol=None):
            raise RuntimeError("database read unavailable")

    engine = engine_module.Engine(SimpleNamespace(), BrokenStore(), notify=lambda *a, **k: True)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "FNO", tick=0.05)
    engine.states = {"RELIANCE": engine_module.SymbolState(info)}
    engine.uni = SimpleNamespace(ready=True)
    engine.scanner_lease = FakeLease()
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    expected = engine_module.latest_eligible_bar(now)
    index = pd.date_range(end=expected, periods=45, freq="5min")
    frame = pd.DataFrame({
        "open":100.0, "high":101.0, "low":99.0,
        "close":100.0, "volume":1000.0,
    }, index=index)
    features = SimpleNamespace(bar_ts=expected, bar_end=expected + timedelta(minutes=5))
    monkeypatch.setattr(engine, "ensure_universe", lambda _now: None)
    monkeypatch.setattr(engine, "_load_many", lambda _now, _expected: {"RELIANCE": frame})
    monkeypatch.setattr(engine_module, "add_indicators", lambda value: value)
    monkeypatch.setattr(engine_module, "compute_features", lambda _frame, _minimum: features)
    monkeypatch.setattr(engine, "_track_open", lambda *args: [])
    monkeypatch.setattr(engine, "_track_option_quotes", lambda *args: None)
    monkeypatch.setattr(engine, "_deliver_pending", lambda *args: None)
    monkeypatch.setattr(engine_module.config, "ENTRY_TRAINING_ENABLED", False)
    called = []
    for module_id, strategy in engine_module.MODULES.items():
        monkeypatch.setitem(engine_module.ENGINE_ENABLED, module_id, module_id == "A")
        monkeypatch.setattr(strategy, "evaluate", lambda *args, selected=module_id: called.append(selected))
    result = engine.run_boundary(now)
    assert called == []
    assert result["A"]["scope"] == "open_signals_unavailable"
    assert result["A"]["system_errors"]["open_signals_read_failed"] == 1
    assert "open_signals_read_failed" not in result["A"]["rejects"]



def test_engine_a_skips_new_signal_while_same_symbol_trade_is_active(monkeypatch):
    class ActiveStore:
        def open_signals(self, day, module=None, symbol=None):
            return [{"id": 99, "symbol": "RELIANCE", "status": "OPEN"}]

    engine = engine_module.Engine(SimpleNamespace(), ActiveStore(), notify=lambda *a, **k: True)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "FNO", tick=0.05)
    engine.states = {"RELIANCE": engine_module.SymbolState(info)}
    engine.uni = SimpleNamespace(ready=True)
    engine.scanner_lease = FakeLease()
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    expected = engine_module.latest_eligible_bar(now)
    index = pd.date_range(end=expected, periods=45, freq="5min")
    frame = pd.DataFrame({
        "open":100.0, "high":101.0, "low":99.0,
        "close":100.0, "volume":1000.0,
    }, index=index)
    features = SimpleNamespace(bar_ts=expected, bar_end=expected + timedelta(minutes=5))
    monkeypatch.setattr(engine, "ensure_universe", lambda _now: None)
    monkeypatch.setattr(engine, "_load_many", lambda _now, _expected: {"RELIANCE": frame})
    monkeypatch.setattr(engine_module, "add_indicators", lambda value: value)
    monkeypatch.setattr(engine_module, "compute_features", lambda _frame, _minimum: features)
    monkeypatch.setattr(engine, "_track_open", lambda *args: [{"id": 99, "status": "OPEN"}])
    monkeypatch.setattr(engine, "_track_option_quotes", lambda *args: None)
    monkeypatch.setattr(engine, "_deliver_pending", lambda *args: None)
    monkeypatch.setattr(engine_module.config, "ENTRY_TRAINING_ENABLED", False)
    called = []
    for module_id, strategy in engine_module.MODULES.items():
        monkeypatch.setitem(engine_module.ENGINE_ENABLED, module_id, module_id == "A")
        monkeypatch.setattr(strategy, "evaluate", lambda *args, selected=module_id: called.append(selected))
    result = engine.run_boundary(now)
    assert called == []
    assert result["A"]["rejects"]["active_a_trade"] == 1



def test_sampler_sync_does_not_treat_unloaded_open_symbols_as_closed(monkeypatch):
    open_row = {
        "id": 44, "module": "A", "symbol": "RELIANCE", "status": "OPEN",
        "option_tracking": {"instrument_key": "RELIANCE_OPT"},
    }

    class OpenStore(FakeStore):
        def open_signals(self, day, module=None, symbol=None):
            return [open_row] if module == "A" else []

    class Sampler:
        def __init__(self):
            self.calls = []
        def sync_open_signals(self, rows, module=None, now=None):
            self.calls.append((list(rows), module))

    sampler = Sampler()
    engine = engine_module.Engine(SimpleNamespace(), OpenStore(), notify=lambda *a, **k: True)
    engine.option_quote_sampler = sampler
    engine.uni = SimpleNamespace(ready=True)
    engine.scanner_lease = FakeLease()
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    monkeypatch.setattr(engine, "ensure_universe", lambda _now: None)
    monkeypatch.setattr(engine, "_load_many", lambda _now, _expected: {})
    monkeypatch.setattr(engine, "_deliver_pending", lambda *args: None)
    monkeypatch.setattr(engine_module.config, "ENTRY_TRAINING_ENABLED", False)
    for module_id in engine_module.MODULES:
        monkeypatch.setitem(engine_module.ENGINE_ENABLED, module_id, module_id == "A")

    engine.run_boundary(now)

    # The DB snapshot is complete, but the prepared market-data set is empty.
    # That must not cause the still-open signal to disappear from the sampler.
    assert len(sampler.calls) == 1
    assert sampler.calls[0][1] == "A"
    assert [row["id"] for row in sampler.calls[0][0]] == [44]


def test_track_open_passes_exact_exit_confirmation_time_to_option_sampler(monkeypatch):
    exit_time = datetime.fromisoformat("2026-12-01T10:35:00+05:30")

    class Store:
        def update_excursions(self, *args):
            return None
        def update_target_times(self, *args):
            return None
        def update_outcome(self, sid, status, r_result, closed_at=None):
            self.closed = (sid, status, closed_at)

    class Sampler:
        def __init__(self):
            self.closed = None
        def mark_signal_closed(self, row, closed_at):
            self.closed = (row["id"], closed_at)

    store, sampler = Store(), Sampler()
    engine = engine_module.Engine(SimpleNamespace(), store, notify=lambda *a, **k: True)
    engine.option_quote_sampler = sampler
    row = {
        "id": 55, "status": "OPEN", "module": "A", "symbol": "RELIANCE",
        "option_tracking": {"instrument_key": "RELIANCE_OPT"},
    }
    monkeypatch.setattr(
        engine_module, "simulate_with_exit_time",
        lambda *_args: ("TP2", 2.0, exit_time),
    )
    monkeypatch.setattr(engine_module, "measure_excursions", lambda *_args: (1.0, -0.2, 3, None))
    monkeypatch.setattr(engine_module, "measure_target_times", lambda *_args: (2, 4))
    active = engine._track_open(
        "A", "RELIANCE", pd.DataFrame(), exit_time,
        {"rejects": {}}, rows=[row],
    )
    assert active == []
    assert store.closed == (55, "TP2", exit_time)
    assert sampler.closed == (55, exit_time)


class RecordingLease:
    def __init__(self, acquired=True):
        self.acquired = acquired
        self.contended = not acquired
        self.lost = False
        self.started = False
        self.released = False

    def acquire(self):
        return self.acquired

    def start_heartbeat(self):
        self.started = True

    def release(self):
        self.released = True


def test_housekeeping_delivers_outbox_only_under_scanner_lease():
    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    lease = RecordingLease(acquired=True)
    engine.scanner_lease = lease
    delivered = []
    engine._deliver_pending = lambda diag: delivered.append(diag)
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")

    engine.housekeeping(now)

    assert len(delivered) == 1
    assert lease.started
    assert lease.released
    assert engine._last_outbox_poll_at == now


def test_housekeeping_skips_outbox_when_another_instance_owns_scanner_lease():
    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    lease = RecordingLease(acquired=False)
    engine.scanner_lease = lease
    delivered = []
    engine._deliver_pending = lambda diag: delivered.append(diag)
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")

    engine.housekeeping(now)

    assert delivered == []
    assert engine._last_outbox_poll_at is None
    assert engine.scanner_lease_standby
    assert not lease.started
    assert not lease.released


def test_housekeeping_skips_outbox_when_local_scan_lock_is_busy():
    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    lease = RecordingLease(acquired=True)
    engine.scanner_lease = lease
    delivered = []
    engine._deliver_pending = lambda diag: delivered.append(diag)
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    assert engine.lock.acquire(blocking=False)
    try:
        engine.housekeeping(now)
    finally:
        engine.lock.release()

    assert delivered == []
    assert engine._last_outbox_poll_at is None
    assert not lease.started
    assert not lease.released


def test_load_many_preserves_reason_when_symbol_returns_no_candles(monkeypatch):
    import pandas as pd

    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "FNO", tick=0.05)
    state = engine_module.SymbolState(info, err="historical warm-up returned no bars")
    engine.states = {"RELIANCE": state}
    monkeypatch.setattr(engine, "_load_one", lambda *_args: pd.DataFrame(columns=engine_module.OHLCV))
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    result = engine._load_many(now, engine_module.latest_eligible_bar(now))
    assert result["RELIANCE"].empty
    assert state.err == "historical warm-up returned no bars"


def test_cycle_exposes_per_symbol_data_rejections_in_status(monkeypatch):
    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "FNO", tick=0.05)
    state = engine_module.SymbolState(info, err="UpstoxError: temporary data failure")
    engine.states = {"RELIANCE": state}
    engine.uni = SimpleNamespace(ready=True)
    engine.scanner_lease = FakeLease()
    now = datetime.fromisoformat("2026-12-01T10:36:06+05:30")
    monkeypatch.setattr(engine, "ensure_universe", lambda _now: None)
    monkeypatch.setattr(engine, "_load_many", lambda _now, _expected: {"RELIANCE": None})
    monkeypatch.setattr(engine, "_deliver_pending", lambda *_args: None)
    monkeypatch.setattr(engine_module.config, "ENTRY_TRAINING_ENABLED", False)
    for module_id in engine_module.MODULES:
        monkeypatch.setitem(engine_module.ENGINE_ENABLED, module_id, True)
    result = engine.run_boundary(now)
    for module_id in ("A", "HYBRID"):
        assert result[module_id]["data_rejects"] == {"data_fetch_error": 1}
        assert result[module_id]["data_unavailable"]["RELIANCE"]["detail"].startswith("UpstoxError")
        assert engine.last_cycle_result[module_id]["data_rejects"] == {"data_fetch_error": 1}


def test_persist_and_notify_routes_string_signal_directions_without_type_error(monkeypatch):
    engine = engine_module.Engine(SimpleNamespace(), FakeStore(), notify=lambda *a, **k: True)
    monkeypatch.setattr(engine, "_option_for", lambda *_args: None)
    for direction, expected in (("LONG", "call"), ("SHORT", "put")):
        diag = {"rejects": Counter()}
        signal = SimpleNamespace(side=direction, module="A", symbol="RELIANCE")
        assert engine._persist_and_notify(signal, datetime.now().astimezone(), diag) is False
        assert diag["qualified_direction"][expected] == 1
        assert diag["option_rejects"]["contract_selection_failed"] == 1
