from app.readiness import scanner_coverage, scanner_coverage_by_engine


def test_full_coverage_is_complete():
    assert scanner_coverage(150, 150, 150)["complete"] is True


def test_partial_loaded_or_stale_coverage_is_not_complete():
    partial = scanner_coverage(150, 149, 149)
    assert partial["complete"] is False
    assert partial["missing"] == 1
    assert partial["stale_or_unfresh"] == 1

    stale = scanner_coverage(150, 150, 149)
    assert stale["complete"] is False
    assert stale["missing"] == 0
    assert stale["stale_or_unfresh"] == 1


def test_zero_and_over_counted_coverage_are_not_complete():
    assert scanner_coverage(150, 0, 0)["complete"] is False
    assert scanner_coverage(150, 151, 151)["complete"] is False


def _result(loaded=150, fresh=150, symbols=150):
    return {"scope": "full", "symbols": symbols, "loaded": loaded, "fresh": fresh}


def test_both_engines_must_have_full_fresh_coverage():
    coverage, error, failed = scanner_coverage_by_engine({
        "A": _result(),
        "HYBRID": _result(),
    }, 150)
    assert error == ""
    assert failed is None
    assert set(coverage) == {"A", "HYBRID"}
    assert coverage["A"]["complete"] is True
    assert coverage["HYBRID"]["complete"] is True


def test_hybrid_partial_coverage_fails_even_when_engine_a_is_complete():
    coverage, error, failed = scanner_coverage_by_engine({
        "A": _result(),
        "HYBRID": _result(loaded=150, fresh=149),
    }, 150)
    assert error == "scanner_fresh_data_incomplete"
    assert failed == "HYBRID"
    assert coverage["A"]["complete"] is True
    assert coverage["HYBRID"]["complete"] is False


def test_missing_required_engine_fails_readiness():
    coverage, error, failed = scanner_coverage_by_engine({
        "A": _result(),
    }, 150)
    assert error == "scanner_result_invalid"
    assert failed == "HYBRID"


def test_wrong_expected_symbol_count_fails_readiness():
    coverage, error, failed = scanner_coverage_by_engine({
        "A": _result(symbols=149),
        "HYBRID": _result(),
    }, 150)
    assert error == "scanner_symbol_count_mismatch"
    assert failed == "A"
