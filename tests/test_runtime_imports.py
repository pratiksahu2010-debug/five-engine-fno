def test_two_engine_runtime_and_fastapi_app_import():
    from app.engine import ENGINE_ENABLED, MODULES
    from app.signal_engines import ENGINE_IDS
    from app.web import app
    assert set(MODULES) == {"A", "HYBRID"}
    assert set(ENGINE_ENABLED) == set(MODULES)
    assert set(ENGINE_IDS) == set(MODULES)
    assert app is not None


def test_retained_engines_are_disabled_by_default_until_validated():
    from app.engine import ENGINE_ENABLED
    assert ENGINE_ENABLED == {"A": False, "HYBRID": False}
