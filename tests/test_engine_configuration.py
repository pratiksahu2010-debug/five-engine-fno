import pytest

from app.config import engine_configuration_error


@pytest.mark.parametrize(
    ("enable_a", "enable_hybrid", "expected"),
    [
        (True, True, ""),
        (False, True, "required_engines_disabled:A"),
        (True, False, "required_engines_disabled:HYBRID"),
        (False, False, "required_engines_disabled:A,HYBRID"),
    ],
)
def test_both_approved_engines_are_required(enable_a, enable_hybrid, expected):
    assert engine_configuration_error(enable_a, enable_hybrid) == expected
