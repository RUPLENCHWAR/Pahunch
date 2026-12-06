from app import __version__


def test_health_reports_database_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["version"] == __version__


def test_every_response_has_correlation_id(client):
    r = client.get("/health")
    assert len(r.headers["X-Correlation-Id"]) == 32


def test_incoming_correlation_id_is_echoed(client):
    r = client.get("/health", headers={"X-Correlation-Id": "demo-request-0001"})
    assert r.headers["X-Correlation-Id"] == "demo-request-0001"


def test_unsafe_correlation_id_is_replaced(client):
    r = client.get("/health", headers={"X-Correlation-Id": "<script>"})
    assert r.headers["X-Correlation-Id"] != "<script>"


def test_meta_lists_languages_and_thresholds(client):
    body = client.get("/api/v1/meta").json()
    codes = [lang["code"] for lang in body["languages"]]
    assert codes == ["hinglish", "hi-IN", "en-IN", "gu-IN", "mr-IN"]  # exactly the five agreed languages
    assert body["undo_window_seconds"] == 60
    assert body["thresholds"] == {"high_value_damage_paise": 500000, "low_confidence": 0.7}


def test_unknown_route_uses_error_envelope(client):
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    body = r.json()
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["correlation_id"] == r.headers["X-Correlation-Id"]


def test_health_degrades_when_database_is_down(monkeypatch, client):
    import app.api.system as system

    async def _down() -> bool:
        return False

    monkeypatch.setattr(system, "check_database", _down)
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["database"] == "error"
