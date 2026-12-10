import pytest

from app.signal_engines.engine_a_v2_management import update_dynamic_stop


def test_fixed_stop_never_moves():
    result = update_dynamic_stop(
        "fixed", "LONG", 100, 98, 98, 100.5, 1, 100.2, 0.8, 2
    )
    assert result.stop == 98
    assert not result.activated


def test_breakeven_waits_for_completed_075r_and_includes_costs():
    before = update_dynamic_stop(
        "breakeven", "LONG", 100, 98, 98, 100.5, 1, 100.2, 0.74, 2,
        breakeven_cost_points=0.12,
    )
    after = update_dynamic_stop(
        "breakeven", "LONG", 100, 98, 98, 101, 1, 100.8, 0.75, 2,
        breakeven_cost_points=0.12,
    )
    assert before.stop == 98 and not before.activated
    assert after.stop == pytest.approx(100.12)
    assert after.activated


def test_atr_trailing_activates_at_1r_and_never_loosens():
    active = update_dynamic_stop(
        "atr_trailing", "LONG", 100, 98, 98, 102.5, 1, 102, 1.0, 2,
        atr_trail_multiple=1.5,
    )
    weaker = update_dynamic_stop(
        "atr_trailing", "LONG", 100, 98, active.stop, 101.0, 1, 101, 1.1, 2,
        atr_trail_multiple=1.5,
    )
    assert active.stop == 101.0
    assert weaker.stop == active.stop


def test_ema9_trailing_short_never_moves_stop_up():
    active = update_dynamic_stop(
        "ema9_trailing", "SHORT", 100, 102, 102, 97.5, 1, 98, 1.0, 2,
        ema_buffer_atr=0.1,
    )
    assert active.stop == pytest.approx(98.1)
    assert active.activated


def test_partial_profit_books_half_and_moves_remaining_stop_to_breakeven():
    result = update_dynamic_stop(
        "partial_1r_to_2r", "LONG", 100, 98, 98, 102, 1, 101.5, 1.0, 2
    )
    assert result.stop == 100
    assert result.partial_fraction == 0.5
    assert result.activated


def test_invalid_inputs_and_unknown_method_fail_closed():
    with pytest.raises(ValueError):
        update_dynamic_stop(
            "fixed", "LONG", 100, 98, 98, 100, 0, 100, 1, 2
        )
    with pytest.raises(ValueError):
        update_dynamic_stop(
            "unknown", "LONG", 100, 98, 98, 100, 1, 100, 1, 2
        )
