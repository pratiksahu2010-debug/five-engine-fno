from datetime import datetime, timezone
from types import SimpleNamespace

from app.option_quote_sampler import OptionQuoteSampler
from app.roe import calculate_net_option_roe


def _signal(module):
    return {
        "id": 21,
        "module": module,
        "symbol": "NIFTY",
        "side": "LONG",
        "closed_at": "2026-12-01T10:00:00+05:30",
        "option_tracking": {
            "contract_research": {
                "ITM": {
                    "status": "SELECTED",
                    "instrument_key": f"{module}_ITM",
                    "entry_price": 100.0,
                    "entry_source": "ASK",
                    "entry_ask_qty": 50,
                    "estimated_total_cost_pct": 0.5,
                    "lot_size": 50,
                }
            }
        },
    }


def test_same_net_roe_calculation_supports_both_retained_engines():
    quote = {
        "signal_id": 21,
        "instrument_key": "A_ITM",
        "quote_received_at": "2026-12-01T10:00:01+05:30",
        "quote_timestamp": "2026-12-01T10:00:01+05:30",
        "book_received_at": "2026-12-01T10:00:01+05:30",
        "bid": 110.0,
        "bid_qty": 50,
        "quote_age_sec": 1,
        "book_quote_age_sec": 1,
    }
    a = calculate_net_option_roe(_signal("A"), [quote])
    hybrid_quote = dict(quote, instrument_key="HYBRID_ITM")
    hybrid = calculate_net_option_roe(_signal("HYBRID"), [hybrid_quote])
    assert a["net_roe_pct"] == hybrid["net_roe_pct"] == 8.7997


def test_sampler_tracks_and_closes_a_and_hybrid_independently():
    now = datetime(2026, 12, 1, 4, 30, tzinfo=timezone.utc)
    quotes = {
        "A_KEY": {"exchange_ts_ms": int(now.timestamp() * 1000),
                  "received_at_ms": int(now.timestamp() * 1000), "ltp": 10.0,
                  "bid": 9.9, "ask": 10.1},
        "H_KEY": {"exchange_ts_ms": int(now.timestamp() * 1000),
                  "received_at_ms": int(now.timestamp() * 1000), "ltp": 20.0,
                  "bid": 19.9, "ask": 20.1},
    }
    store = SimpleNamespace(add_option_quote_observations=lambda rows: len(rows))
    sampler = OptionQuoteSampler(SimpleNamespace(quote=lambda key: quotes.get(key)), store)
    sampler.sync_open_signals([{
        "id": 1, "module": "A", "option_tracking": {"instrument_key": "A_KEY"}
    }], module="A", now=now)
    sampler.sync_open_signals([{
        "id": 2, "module": "HYBRID", "option_tracking": {"instrument_key": "H_KEY"}
    }], module="HYBRID", now=now)
    assert sampler.diagnostics()["tracked_signals"] == 2

    # Closing one engine must not close the other engine's sampler state.
    sampler.sync_open_signals([], module="A", now=now)
    assert sampler._signals[1]["closed_at"] == now
    assert sampler._signals[2]["closed_at"] is None
