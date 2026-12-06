from app.options import initial_option_tracking, update_option_tracking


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



def test_otm_research_tracking_is_independent_from_selected_contract():
    primary = initial_option_tracking("NSE_FO|ATM", quote(), 20)
    otm = initial_option_tracking(
        "NSE_FO|OTM",
        quote(timestamp="2026-12-01T04:00:00+00:00", bid=4.0, ask=4.2, ltp=4.1),
        20,
    )
    state = {**primary, "otm_research": {**otm, "status": "OBSERVATION_ONLY"}}
    next_quote = quote(timestamp="2026-12-01T04:00:05+00:00", bid=11.0, ask=11.2, ltp=11.1)
    updated_primary = update_option_tracking(state, next_quote, 20)
    updated_otm = update_option_tracking(
        updated_primary["otm_research"],
        quote(timestamp="2026-12-01T04:00:05+00:00", bid=4.5, ask=4.7, ltp=4.6),
        20,
    )
    assert updated_primary["instrument_key"] == "NSE_FO|ATM"
    assert updated_primary["otm_research"]["instrument_key"] == "NSE_FO|OTM"
    assert updated_primary["otm_research"]["mfe_points"] == 0.0
    assert round(updated_otm["mfe_points"], 6) == 0.3
    assert updated_otm["status"] == "OBSERVATION_ONLY"


def test_initial_tracking_rejects_missing_or_zero_ask_quantity_even_with_ltp():
    missing = quote()
    missing.pop("ask_qty")
    state = initial_option_tracking("NSE_FO|TEST", missing, 20)
    assert state["entry_price"] is None
    assert state["entry_source"] == "MISSING"

    zero = initial_option_tracking("NSE_FO|TEST", quote() | {"ask_qty": 0}, 20)
    assert zero["entry_price"] is None
    assert zero["entry_source"] == "MISSING"


def test_premium_excursion_does_not_fall_back_to_ltp_without_bid_quantity():
    state = initial_option_tracking("NSE_FO|TEST", quote(), 20)
    no_size = quote(timestamp="2026-12-01T04:00:05+00:00", bid=12.0)
    no_size.pop("bid_qty")
    updated = update_option_tracking(state, no_size, 20)
    assert updated["mfe_points"] == state["mfe_points"]
    assert updated["quote_samples"] == state["quote_samples"]
