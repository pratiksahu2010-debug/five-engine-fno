"""Pure scanner coverage calculations shared by readiness and tests."""


def scanner_coverage(expected: int, loaded: int, fresh: int) -> dict:
    """Describe full-universe coverage for a production entry scan.

    A scanner is complete only when every configured instrument was loaded
    and every loaded instrument has fresh candles. Extra counts are treated
    as inconsistent rather than silently accepted.
    """
    expected = int(expected)
    loaded = int(loaded)
    fresh = int(fresh)
    return {
        "expected": expected,
        "loaded": loaded,
        "fresh": fresh,
        "missing": max(0, expected - loaded),
        "stale_or_unfresh": max(0, expected - fresh),
        "complete": expected > 0 and loaded == expected and fresh == expected,
    }
