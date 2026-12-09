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


def scanner_coverage_by_engine(
    engine_results: dict,
    expected: int,
    required_engines=("A", "HYBRID"),
):
    """Require complete fresh coverage independently from every required engine."""
    if not isinstance(engine_results, dict):
        return {}, "scanner_result_invalid", None

    coverage_by_engine = {}
    for engine_name in required_engines:
        result = engine_results.get(engine_name)
        if not isinstance(result, dict) or result.get("scope") == "disabled":
            return coverage_by_engine, "scanner_result_invalid", engine_name
        try:
            scanner_expected = int(result.get("symbols") or 0)
            loaded = int(result.get("loaded") or 0)
            fresh = int(result.get("fresh") or 0)
        except (TypeError, ValueError, OverflowError):
            return coverage_by_engine, "scanner_result_invalid", engine_name

        coverage = scanner_coverage(expected, loaded, fresh)
        coverage["scanner_expected"] = scanner_expected
        coverage_by_engine[engine_name] = coverage

        if scanner_expected != expected:
            return coverage_by_engine, "scanner_symbol_count_mismatch", engine_name
        if loaded != expected:
            return coverage_by_engine, "scanner_data_incomplete", engine_name
        if fresh != expected:
            return coverage_by_engine, "scanner_fresh_data_incomplete", engine_name

    return coverage_by_engine, "", None
