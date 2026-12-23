from pathlib import Path

from infra.rag.config import RagSettings
from ingest.build_index import build_index_from_chunks
from ingest.chunk import write_chunks_jsonl
from ingest.schemas import ChunkRecord


class _FakeEmbeddingProvider:
    def embed_documents(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        return [[0.5, 0.5, 0.5] for _ in texts]


class _FakeChromaCollection:
    def __init__(self) -> None:
        self.upserts = []

    def upsert(self, **kwargs) -> None:
        self.upserts.append(kwargs)


class _FakeChunkRepo:
    def __init__(self) -> None:
        self.upserted = []
        self.deleted_not_in = set()

    def upsert_many(self, chunks) -> int:
        self.upserted = list(chunks)
        return len(self.upserted)

    def delete_not_in(self, active_ids: set[str]) -> int:
        self.deleted_not_in = active_ids
        return 0


class _FakeManifestRepo:
    def __init__(self) -> None:
        self.active = None

    def save_active(self, manifest):
        self.active = manifest
        return manifest


def test_build_index_populates_chroma_mongo_and_writes_manifest(tmp_path: Path):
    chunks_path = tmp_path / "index" / "chunks.jsonl"
    manifest_path = tmp_path / "index" / "manifest.json"
    sample_chunks = [
        ChunkRecord(
            chunk_id="MS_ALTO_RISCO_2022_T001",
            doc="MS_ALTO_RISCO_2022",
            title="Manual de Gestação de Alto Risco",
            type="table",
            page_start=120,
            page_end=120,
            page_labels=["118"],
            text_for_index="Sulfato de magnésio",
            content="| Fármaco | Dose |\n|---|---|\n| Sulfato | 4g |",
            extraction_method="vlm",
            reviewed=True,
            reviewed_by="Marina",
        ),
        ChunkRecord(
            chunk_id="MS_CADERNETA_GESTANTE_P0001",
            doc="MS_CADERNETA_GESTANTE",
            title="Caderneta Brasileira da Gestante",
            type="text",
            page_start=5,
            page_end=5,
            page_labels=["5"],
            text_for_index="Sinais de alerta",
            content="Procure atendimento imediato se houver dor de cabeça forte.",
            extraction_method="native",
            reviewed="auto",
        ),
    ]
    write_chunks_jsonl(sample_chunks, chunks_path)

    chroma = _FakeChromaCollection()
    chunk_repo = _FakeChunkRepo()
    manifest_repo = _FakeManifestRepo()

    manifest = build_index_from_chunks(
        chunks_path=chunks_path,
        manifest_out_path=manifest_path,
        settings=RagSettings(rag_data_dir=tmp_path),
        embedding_provider=_FakeEmbeddingProvider(),
        chroma_collection=chroma,
        chunk_repo=chunk_repo,
        manifest_repo=manifest_repo,
    )

    assert manifest.total_chunks == 2
    assert manifest.counts_by_type == {"table": 1, "text": 1}
    assert manifest_path.exists()
    assert len(chroma.upserts) == 1
    assert len(chunk_repo.upserted) == 2
    assert manifest_repo.active is not None
