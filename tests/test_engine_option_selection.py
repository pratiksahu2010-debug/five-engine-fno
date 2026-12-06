from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd

import app.engine as engine_module
from app.common import Signal, SymbolInfo
from app.universe import OptionRec, Universe


def make_universe(side):
    expiry = datetime(2026, 12, 17)
    option_type = "CE" if side == "LONG" else "PE"
    if side == "LONG":
        strikes = [(95, "ITM"), (100, "ATM"), (105, "OTM")]
    else:
        strikes = [(95, "OTM"), (100, "ATM"), (105, "ITM")]
    records = [
        OptionRec(expiry, strike, option_type, f"{label}_KEY", f"TEST{strike}{option_type}", 25)
        for strike, label in strikes
    ]
    return Universe(options={"TEST": records})


def make_signal(side):
    info = SymbolInfo("TEST", "NSE_EQ|TEST", "normal", underlying="TEST")
    return Signal(
        "A", "TEST", side, pd.Timestamp("2026-12-07 10:00", tz="Asia/Kolkata"),
        100.0, 98.8 if side == "LONG" else 101.2,
        101.8 if side == "LONG" else 98.2,
        102.4 if side == "LONG" else 97.6,
        1.0, 85, "test", [], info,
    )


def test_call_selects_only_liquid_atm_or_itm_and_tracks_otm_separately(monkeypatch):
    monkeypatch.setattr(engine_module, "snapshot_metrics", lambda raw: raw)
    monkeypatch.setattr(
        engine_module, "validate_option_liquidity",
        lambda metrics, *_args: (bool(metrics.get("valid")), "ok" if metrics.get("valid") else "bad"),
    )
    quotes = {
        "ATM_KEY": {"valid": False},
        "ITM_KEY": {"valid": True, "spread_pct": 1.0, "volume": 1000, "oi": 5000},
        # Even though OTM looks most liquid, it is observation-only and cannot be selected.
        "OTM_KEY": {"valid": True, "spread_pct": 0.1, "volume": 100000, "oi": 500000},
    }
    engine = engine_module.Engine(
        SimpleNamespace(full_quotes=lambda _keys: quotes), SimpleNamespace(),
    )
    engine.uni = make_universe("LONG")
    result = engine._option_for(make_signal("LONG"), datetime(2026, 12, 7))
    assert result["moneyness"] == "ITM"
    assert result["_key"] == "ITM_KEY"
    assert result["otm_research"]["instrument_key"] == "OTM_KEY"
    assert result["otm_research"]["status"] == "OBSERVATION_ONLY"
    assert set(result["contract_candidates"]) == {"ATM", "ITM", "OTM"}
    assert result["contract_candidates"]["ATM"]["instrument_key"] == "ATM_KEY"
    assert result["contract_candidates"]["ITM"]["instrument_key"] == "ITM_KEY"
    assert result["contract_candidates"]["ITM"]["status"] == "SELECTED"
    assert result["contract_candidates"]["OTM"]["status"] == "OBSERVATION_ONLY"


def test_put_selects_only_liquid_atm_or_itm_and_tracks_otm_separately(monkeypatch):
    monkeypatch.setattr(engine_module, "snapshot_metrics", lambda raw: raw)
    monkeypatch.setattr(
        engine_module, "validate_option_liquidity",
        lambda metrics, *_args: (bool(metrics.get("valid")), "ok" if metrics.get("valid") else "bad"),
    )
    quotes = {
        "ATM_KEY": {"valid": False},
        "ITM_KEY": {"valid": True, "spread_pct": 1.0, "volume": 1000, "oi": 5000},
        "OTM_KEY": {"valid": True, "spread_pct": 0.1, "volume": 100000, "oi": 500000},
    }
    engine = engine_module.Engine(
        SimpleNamespace(full_quotes=lambda _keys: quotes), SimpleNamespace(),
    )
    engine.uni = make_universe("SHORT")
    result = engine._option_for(make_signal("SHORT"), datetime(2026, 12, 7))
    assert result["moneyness"] == "ITM"
    assert result["_key"] == "ITM_KEY"
    assert result["otm_research"]["instrument_key"] == "OTM_KEY"
    assert result["otm_research"]["status"] == "OBSERVATION_ONLY"
