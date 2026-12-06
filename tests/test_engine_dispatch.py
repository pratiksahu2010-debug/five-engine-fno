from datetime import datetime, timedelta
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
    assert result["A"]["rejects"]["open_signals_read_failed"] == 1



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
