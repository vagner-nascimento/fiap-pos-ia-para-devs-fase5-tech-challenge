from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from infra.rag.config import RagSettings
from models.database.rag import RagManifestDocument
from models.rest.rag import RagHitResponse
from rest.routers import rag as rag_router
from server import create_app
from services.rag_service import NO_ORIENTATION_MESSAGE, RetrieveResult, get_rag_service


class _FakeRagService:
    def __init__(self, result: RetrieveResult, manifest: RagManifestDocument | None) -> None:
        self._result = result
        self._manifest = manifest

    def retrieve(self, query: str, k=None, doc_filter=None, min_score=None) -> RetrieveResult:
        return self._result

    def get_active_manifest(self) -> RagManifestDocument | None:
        return self._manifest

    def refresh_bm25_index(self) -> int:
        return 1


def _build_test_client(monkeypatch, fake_service: _FakeRagService, images_dir: Path) -> TestClient:
    monkeypatch.setattr("server.test_db_connection", lambda: True)
    monkeypatch.setattr("server.test_chroma_connection", lambda: True)
    monkeypatch.setattr("server.get_rag_service", lambda: fake_service)
    settings = RagSettings(rag_images_dir=images_dir)
    monkeypatch.setattr(rag_router, "get_rag_settings", lambda: settings)

    app = create_app()
    # Sobrescreve dependência na sub-aplicação montada em /api
    for route in app.routes:
        mounted = getattr(route, "app", None)
        if mounted is not None and hasattr(mounted, "dependency_overrides"):
            mounted.dependency_overrides[get_rag_service] = lambda: fake_service
    return TestClient(app)


def test_retrieve_endpoint_returns_hits_and_citations(monkeypatch, tmp_path: Path):
    hit = RagHitResponse(
        chunk_id="MS_ALTO_RISCO_2022_T001",
        doc="MS_ALTO_RISCO_2022",
        title="Manual de Gestação de Alto Risco",
        version="1.0",
        type="table",
        page_start=120,
        page_end=120,
        page_labels=["118"],
        section_path=["Síndromes hipertensivas"],
        content="| Fármaco | Dose |\n|---|---|\n| Sulfato de magnésio | 4 g IV |",
        image_paths=["images/p120.png"],
        extraction_method="vlm",
        reviewed=True,
        reviewed_by="Dra. Marina",
        score=0.032,
    )
    fake_result = RetrieveResult(
        trace_id="trace-123",
        query="dose sulfato de magnésio",
        found=True,
        hits=[hit],
        citations_text="o protocolo Manual de Gestação de Alto Risco, p. 118, indica: ...",
    )
    manifest = RagManifestDocument(
        manifest_id="idx_20261214_abc",
        created_at=datetime.now(UTC),
        active=True,
        embedding_model="BAAI/bge-m3",
        chroma_collection="guardia_protocolos",
        chunks_sha256="deadbeef",
        total_chunks=10,
        counts_by_type={"table": 4, "text": 6},
    )
    with _build_test_client(monkeypatch, _FakeRagService(fake_result, manifest), tmp_path) as client:
        resp = client.post("/api/rag/retrieve", json={"query": "dose sulfato de magnésio", "k": 3})
        manifest_resp = client.get("/api/rag/manifest")

    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is True
    assert data["hits"][0]["chunk_id"] == "MS_ALTO_RISCO_2022_T001"
    assert manifest_resp.status_code == 200
    assert manifest_resp.json()["manifest_id"] == "idx_20261214_abc"


def test_retrieve_endpoint_handles_no_orientation(monkeypatch, tmp_path: Path):
    empty_result = RetrieveResult(
        trace_id="trace-empty",
        query="quimioterapia pulmonar",
        found=False,
        hits=[],
        citations_text=NO_ORIENTATION_MESSAGE,
        fallback_message=NO_ORIENTATION_MESSAGE,
    )
    with _build_test_client(monkeypatch, _FakeRagService(empty_result, None), tmp_path) as client:
        resp = client.post("/api/rag/retrieve", json={"query": "quimioterapia pulmonar"})
        manifest_resp = client.get("/api/rag/manifest")

    assert resp.status_code == 200
    assert resp.json()["found"] is False
    assert resp.json()["fallback_message"] == NO_ORIENTATION_MESSAGE
    assert manifest_resp.status_code == 404


def test_images_endpoint_serves_file_and_blocks_path_traversal(monkeypatch, tmp_path: Path):
    img_dir = tmp_path / "diagnostico"
    (img_dir / "images").mkdir(parents=True)
    sample_png = img_dir / "images" / "p001.png"
    sample_png.write_bytes(b"\x89PNG\r\n\x1a\n")

    outside = tmp_path / "secret.txt"
    outside.write_text("segredo", encoding="utf-8")

    empty_result = RetrieveResult(
        trace_id="t",
        query="q",
        found=False,
        hits=[],
        citations_text=NO_ORIENTATION_MESSAGE,
        fallback_message=NO_ORIENTATION_MESSAGE,
    )
    with _build_test_client(monkeypatch, _FakeRagService(empty_result, None), img_dir) as client:
        ok_resp = client.get("/api/rag/images/images/p001.png")
        trav_resp = client.get("/api/rag/images/..%2Fsecret.txt")
        missing_resp = client.get("/api/rag/images/images/nao_existe.png")

    assert ok_resp.status_code == 200
    assert trav_resp.status_code in (400, 403, 404)
    assert missing_resp.status_code == 404
