from fastapi.testclient import TestClient

from rest.routers import health as health_router
from server import create_app


def test_health_reports_healthy_when_mongo_and_chroma_ok(monkeypatch):
    monkeypatch.setattr("server.test_db_connection", lambda: True)
    monkeypatch.setattr("server.test_chroma_connection", lambda: True)
    monkeypatch.setattr(health_router, "test_mongo_connection", lambda: True)
    monkeypatch.setattr(health_router, "test_chroma_connection", lambda: True)

    class _FakeService:
        def refresh_bm25_index(self):
            return 0

    monkeypatch.setattr("server.get_rag_service", lambda: _FakeService())

    with TestClient(create_app()) as client:
        resp = client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["database"] == "healthy"
    assert body["vector_store"] == "healthy"


def test_health_reports_degraded_when_chroma_down(monkeypatch):
    monkeypatch.setattr("server.test_db_connection", lambda: True)
    monkeypatch.setattr("server.test_chroma_connection", lambda: False)
    monkeypatch.setattr(health_router, "test_mongo_connection", lambda: True)
    monkeypatch.setattr(health_router, "test_chroma_connection", lambda: False)

    class _FakeService:
        def refresh_bm25_index(self):
            return 0

    monkeypatch.setattr("server.get_rag_service", lambda: _FakeService())

    with TestClient(create_app()) as client:
        resp = client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"] == "healthy"
    assert body["vector_store"] == "unhealthy"
