def test_five_engine_runtime_and_fastapi_app_import():
    from app.engine import ENGINE_ENABLED, MODULES
    from app.web import app

    assert set(MODULES) == {"A", "D", "G", "MORNING_V1", "HYBRID"}
    assert set(ENGINE_ENABLED) == set(MODULES)
    assert app is not None
