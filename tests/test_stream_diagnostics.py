from types import SimpleNamespace

import app.engine as engine_module
from app.engine import Engine


def _engine():
    engine = Engine.__new__(Engine)
    engine.last_cycle_result = {}
    engine.last_cycle_error = ""
    engine.scanner_lease_standby = False
    engine.scanner_lease = SimpleNamespace(lost=False)
    engine.diag = {}
    engine.client = SimpleNamespace(diagnostics=lambda: {"auth_failed": False})
    engine.market_stream = None
    engine.option_quote_sampler = None
    return engine


def test_diagnostics_expose_market_stream_and_sampler_health():
    engine = _engine()
    engine.market_stream = SimpleNamespace(
        diagnostics=lambda: {
            "connected": True, "thread_alive": True,
            "subscribed_symbols": 150, "ticks": 100,
        }
    )
    engine.option_quote_sampler = SimpleNamespace(
        diagnostics=lambda: {
            "running": True, "tracked_signals": 2,
            "tracked_contracts": 4, "samples_written": 12,
        }
    )

    result = engine.diag_json()

    assert result["market_stream"]["connected"] is True
    assert result["market_stream"]["subscribed_symbols"] == 150
    assert result["option_quote_sampler"]["running"] is True
    assert result["option_quote_sampler"]["samples_written"] == 12


def test_diagnostics_explain_when_optional_stream_is_not_started(monkeypatch):
    monkeypatch.setattr(engine_module, "UPSTOX_STREAM_ENABLED", True)
    result = _engine().diag_json()

    assert result["market_stream"]["enabled"] is True
    assert result["market_stream"]["started"] is False
    assert result["market_stream"]["reason"] == "not_started_universe_or_token_unavailable"
    assert result["option_quote_sampler"]["running"] is False
