def test_ping_is_silent_and_does_not_initialize_services(monkeypatch):
    import app.web as web

    def fail_if_initialized():
        raise AssertionError("/ping must not initialize bot services")

    monkeypatch.setattr(web, "_init", fail_if_initialized)

    response = web.ping()

    assert response.status_code == 200
    assert response.body == b""
    assert response.headers.get("content-length") == "0"


def test_ping_route_accepts_get_and_head_without_public_schema_entry():
    from app.web import app

    route = next(route for route in app.routes if getattr(route, "path", None) == "/ping")
    assert route.methods == {"GET", "HEAD"}
    assert route.include_in_schema is False
