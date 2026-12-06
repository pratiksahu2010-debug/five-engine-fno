
from types import SimpleNamespace

import app.engine as engine_module
from app.options import initial_option_tracking


def quote(age=2, timestamp="2026-12-01T04:00:00+00:00", bid=10.0, ask=10.2, ltp=10.1):
    return {
        "quote_age_sec": age,
        "quote_timestamp": timestamp,
        "bid": bid,
        "ask": ask,
        "bid_qty": 10,
        "ask_qty": 12,
        "ltp": ltp,
    }


def test_engine_persists_independent_atm_itm_otm_quote_excursions(monkeypatch):
    monkeypatch.setattr(engine_module, "snapshot_metrics", lambda raw: raw)
    base_ts = "2026-12-01T04:00:00+00:00"
    next_ts = "2026-12-01T04:00:05+00:00"

    def initial(key, bid, ask):
        return {
            **initial_option_tracking(
                key,
                quote(timestamp=base_ts, bid=bid, ask=ask, ltp=(bid + ask) / 2),
                20,
            ),
            "moneyness": key.rsplit("|", 1)[-1],
            "status": "SELECTED" if key.endswith("|ITM") else "OBSERVATION_ONLY",
        }

    tracking = {
        "instrument_key": "NSE_FO|ITM",
        "entry_price": 10.2,
        "entry_quote_timestamp": base_ts,
        "mfe_points": 0.0,
        "mae_points": 0.0,
        "quote_samples": 1,
        "contract_research": {
            "ATM": initial("NSE_FO|ATM", 8.0, 8.2),
            "ITM": initial("NSE_FO|ITM", 10.0, 10.2),
            "OTM": initial("NSE_FO|OTM", 4.0, 4.2),
        },
    }
    marks = {
        "NSE_FO|ATM": quote(timestamp=next_ts, bid=8.5, ask=8.7, ltp=8.6),
        "NSE_FO|ITM": quote(timestamp=next_ts, bid=11.0, ask=11.2, ltp=11.1),
        "NSE_FO|OTM": quote(timestamp=next_ts, bid=4.5, ask=4.7, ltp=4.6),
    }

    class Store:
        updated = None

        def update_option_tracking(self, _signal_id, value):
            self.updated = value

    store = Store()
    engine = engine_module.Engine(
        SimpleNamespace(full_quotes=lambda keys: {key: marks[key] for key in keys}),
        store,
    )
    engine.market_stream = None
    row = {"id": 77, "option_tracking": tracking}
    engine._track_option_quotes([row], {"rejects": {}})

    result = store.updated["contract_research"]
    assert round(result["ATM"]["mfe_points"], 6) == 0.3
    assert round(result["ITM"]["mfe_points"], 6) == 0.8
    assert round(result["OTM"]["mfe_points"], 6) == 0.3
    assert result["ITM"]["status"] == "SELECTED"
    assert result["ATM"]["status"] == "OBSERVATION_ONLY"
    assert result["OTM"]["status"] == "OBSERVATION_ONLY"


def test_engine_restores_open_option_subscriptions_for_both_retained_modules():
    from app.common import SymbolInfo

    subscribed = []
    stream = SimpleNamespace(set_keys=lambda keys: subscribed.extend(keys))
    engine = engine_module.Engine.__new__(engine_module.Engine)
    engine.market_stream = stream
    engine.uni = SimpleNamespace(normal=[
        SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "A", tick=0.05),
    ])
    engine._stream_keys = ["NSE_EQ|RELIANCE"]

    engine._ensure_option_stream_keys([
        {
            "module": "A",
            "option_tracking": {
                "instrument_key": "A_PRIMARY",
                "contract_research": {
                    "ATM": {"instrument_key": "A_ATM"},
                    "ITM": {"instrument_key": "A_ITM"},
                },
                "otm_research": {"instrument_key": "A_OTM"},
            },
        },
        {
            "module": "HYBRID",
            "option_tracking": {
                "instrument_key": "H_PRIMARY",
                "contract_research": {
                    "ITM": {"instrument_key": "H_ITM"},
                },
            },
        },
    ])

    assert subscribed[0] == "NSE_EQ|RELIANCE"
    assert set(subscribed[1:]) == {
        "A_PRIMARY", "A_ATM", "A_ITM", "A_OTM", "H_PRIMARY", "H_ITM",
    }
    assert engine._stream_keys == subscribed
