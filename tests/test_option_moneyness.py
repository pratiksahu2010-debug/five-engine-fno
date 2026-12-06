from datetime import datetime, timedelta

from app.universe import OptionRec, Universe, option_moneyness_candidates


def build_universe():
    today = datetime(2026, 12, 7)
    expiry = today + timedelta(days=7)
    later_expiry = today + timedelta(days=14)
    strikes = [90, 95, 100, 105, 110]
    calls = [
        OptionRec(expiry, strike, "CE", f"CE:{strike}", f"TEST{strike}CE", 25)
        for strike in strikes
    ]
    puts = [
        OptionRec(expiry, strike, "PE", f"PE:{strike}", f"TEST{strike}PE", 25)
        for strike in strikes
    ]
    # A closer strike in a later expiry must not displace the nearest expiry.
    calls.append(OptionRec(later_expiry, 100, "CE", "CE:LATER", "TESTLATERCE", 25))
    return Universe(options={"TEST": calls + puts}), today


def test_call_candidates_use_lower_strike_for_itm_and_higher_for_otm():
    universe, today = build_universe()
    result = option_moneyness_candidates(universe, "TEST", 100, "LONG", today)
    assert result["ATM"].strike == 100
    assert result["ITM"].strike == 95
    assert result["OTM"].strike == 105
    assert result["ITM"].otype == result["OTM"].otype == "CE"
    assert result["ATM"].expiry == today + timedelta(days=7)


def test_put_candidates_use_higher_strike_for_itm_and_lower_for_otm():
    universe, today = build_universe()
    result = option_moneyness_candidates(universe, "TEST", 100, "SHORT", today)
    assert result["ATM"].strike == 100
    assert result["ITM"].strike == 105
    assert result["OTM"].strike == 95
    assert result["ITM"].otype == result["OTM"].otype == "PE"


def test_missing_directional_contract_is_returned_as_none():
    universe, today = build_universe()
    universe.options["TEST"] = [
        OptionRec(today + timedelta(days=7), 100, "CE", "CE:ATM", "TEST100CE", 25)
    ]
    result = option_moneyness_candidates(universe, "TEST", 100, "LONG", today)
    assert result["ATM"].strike == 100
    assert result["ITM"] is None
    assert result["OTM"] is None


def test_invalid_side_or_spot_fails_closed():
    universe, today = build_universe()
    assert option_moneyness_candidates(universe, "TEST", 100, "BUY", today) == {
        "ATM": None, "ITM": None, "OTM": None
    }
    assert option_moneyness_candidates(universe, "TEST", 0, "LONG", today) == {
        "ATM": None, "ITM": None, "OTM": None
    }
