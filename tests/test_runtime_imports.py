def test_five_engine_runtime_and_fastapi_app_import():
    from app.engine import ENGINE_ENABLED, MODULES
    from app.web import app

    assert set(MODULES) == {"A", "D", "G", "MORNING_V1", "HYBRID"}
    assert set(ENGINE_ENABLED) == set(MODULES)
    assert app is not None


def test_all_engines_are_disabled_by_default_until_validated():
    from app.engine import ENGINE_ENABLED

    assert ENGINE_ENABLED == {
        "A": False,
        "D": False,
        "G": False,
        "MORNING_V1": False,
        "HYBRID": False,
    }
