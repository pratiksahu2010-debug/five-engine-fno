from app.options import initial_option_tracking, update_option_tracking


def quote(age=2, timestamp="2026-12-01T04:00:00+00:00", bid=10.0, ask=10.2, ltp=10.1):
    return {
        "quote_age_sec": age,
        "quote_timestamp": timestamp,
        "bid": bid,
        "ask": ask,
        "ltp": ltp,
    }


def test_initial_tracking_uses_fresh_ask_as_conservative_long_entry():
    state = initial_option_tracking("NSE_FO|TEST", quote(), 20, 0.5, 10)
    assert state["entry_price"] == 10.2
    assert state["entry_source"] == "ASK"
    assert state["tracking_status"] == "TRACKING"
    assert state["estimated_total_cost_pct"] == 0.7


def test_initial_tracking_does_not_backfill_stale_entry_quote():
    state = initial_option_tracking("NSE_FO|TEST", quote(age=25), 20)
    assert state["entry_price"] is None
    assert state["entry_source"] == "MISSING"
    assert state["tracking_status"] == "MISSING_ENTRY_QUOTE"


def test_premium_excursion_uses_executable_bid_and_tracks_net_after_cost():
    state = initial_option_tracking("NSE_FO|TEST", quote(), 20, fee_pct=0.2)
    updated = update_option_tracking(
        state,
        quote(timestamp="2026-12-01T04:00:05+00:00", bid=11.0, ask=11.2, ltp=11.1),
        20,
    )
    assert round(updated["mfe_points"], 6) == 0.8
    assert updated["mark_source"] == "BID"
    assert round(updated["estimated_net_mfe_pct"], 4) == round((0.8 / 10.2 * 100) - 0.2, 4)


def test_premium_tracking_ignores_stale_or_out_of_order_quotes():
    state = initial_option_tracking("NSE_FO|TEST", quote(), 20)
    stale = update_option_tracking(
        state, quote(age=30, timestamp="2026-12-01T04:00:05+00:00", bid=12.0), 20
    )
    assert stale == state
    out_of_order = update_option_tracking(
        state, quote(timestamp="2026-12-01T03:59:59+00:00", bid=12.0), 20
    )
    assert out_of_order == state
