import pytest

from app.readiness import scanner_coverage


def test_full_universe_is_complete():
    assert scanner_coverage(150, 150, 150) == {
        "expected": 150,
        "loaded": 150,
        "fresh": 150,
        "missing": 0,
        "stale_or_unfresh": 0,
        "complete": True,
    }


@pytest.mark.parametrize(
    ("loaded", "fresh", "missing", "stale"),
    [
        (149, 149, 1, 1),
        (150, 149, 0, 1),
        (135, 135, 15, 15),
        (150, 0, 0, 150),
    ],
)
def test_partial_or_stale_universe_is_not_complete(loaded, fresh, missing, stale):
    result = scanner_coverage(150, loaded, fresh)
    assert result["complete"] is False
    assert result["missing"] == missing
    assert result["stale_or_unfresh"] == stale


@pytest.mark.parametrize(
    ("expected", "loaded", "fresh"),
    [(0, 0, 0), (150, 151, 150), (150, 150, 151)],
)
def test_invalid_or_overcounted_coverage_is_not_complete(expected, loaded, fresh):
    assert scanner_coverage(expected, loaded, fresh)["complete"] is False
