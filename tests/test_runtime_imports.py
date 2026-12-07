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


def test_readiness_rejects_dry_run_mode(monkeypatch):
    import app.web as web

    monkeypatch.setattr(web, "_started", True)
    monkeypatch.setattr(web, "engine", object())
    monkeypatch.setattr(web, "store", object())
    monkeypatch.setattr(web.config, "DRY_RUN", True)

    response = web.readiness()
    assert response.status_code == 503
    assert b"dry_run_enabled" in response.body



def test_readiness_rejects_paused_scanner(monkeypatch):
    import app.web as web
    from types import SimpleNamespace

    monkeypatch.setattr(web, "_started", True)
    monkeypatch.setattr(web, "engine", SimpleNamespace(paused=True))
    monkeypatch.setattr(web, "store", object())
    monkeypatch.setattr(web.config, "DRY_RUN", False)

    response = web.readiness()
    assert response.status_code == 503
    assert b"scanner_paused" in response.body