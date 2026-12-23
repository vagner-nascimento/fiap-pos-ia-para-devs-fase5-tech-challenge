from infra.rag.bm25_index import InMemoryBm25Index
from infra.rag.config import RagSettings
from infra.rag.reranker import OptionalReranker
from models.database.rag import RagAuditLogDocument, RagChunkDocument, RagManifestDocument
from services.rag_service import NO_ORIENTATION_MESSAGE, RagService, format_citations


class _FakeEmbedder:
    def embed_query(self, query: str) -> list[float]:
        return [0.1, 0.2, 0.3]


class _FakeChromaCollection:
    def __init__(self, ids: list[str]) -> None:
        self._ids = ids

    def query(self, **kwargs):
        return {"ids": [self._ids]}


class _FakeChunkRepo:
    def __init__(self, chunks: list[RagChunkDocument]) -> None:
        self._by_id = {c.chunk_id: c for c in chunks}

    def list_all(self, doc_filter=None):
        return list(self._by_id.values())

    def find_by_ids(self, chunk_ids: list[str]):
        return {cid: self._by_id[cid] for cid in chunk_ids if cid in self._by_id}


class _FakeManifestRepo:
    def get_active(self):
        return RagManifestDocument(
            manifest_id="idx_test_1",
            embedding_model="BAAI/bge-m3",
            chroma_collection="guardia_protocolos",
            chunks_sha256="abc",
            total_chunks=2,
        )


class _FakeAuditRepo:
    def __init__(self) -> None:
        self.records: list[RagAuditLogDocument] = []

    def record(self, audit_log: RagAuditLogDocument) -> None:
        self.records.append(audit_log)


def _sample_chunks() -> list[RagChunkDocument]:
    return [
        RagChunkDocument(
            chunk_id="C1",
            doc="MS_ALTO_RISCO_2022",
            title="Manual de Gestação de Alto Risco",
            type="table",
            page_start=120,
            page_end=120,
            page_labels=["118"],
            section_path=["Pré-eclâmpsia grave"],
            text_for_index="Sulfato de magnésio pré-eclâmpsia grave dose ataque 4 g",
            content="| Fármaco | Dose |\n|---|---|\n| Sulfato de magnésio | 4 g IV |",
            extraction_method="vlm",
            reviewed=True,
            reviewed_by="Marina",
        ),
        RagChunkDocument(
            chunk_id="C2",
            doc="MS_PRENATAL_BAIXO_RISCO_2013",
            title="Atenção ao Pré-Natal de Baixo Risco",
            type="text",
            page_start=45,
            page_end=45,
            page_labels=["44"],
            section_path=["Consultas"],
            text_for_index="Periodicidade consultas pré-natal habitual mensal quinzenal",
            content="As consultas devem ser mensais até a 28ª semana.",
            extraction_method="native",
            reviewed="auto",
        ),
    ]


def test_hybrid_retrieve_combines_rrf_formats_vlm_notice_and_audits():
    chunks = _sample_chunks()
    bm25 = InMemoryBm25Index()
    bm25.build(chunks)
    audit_repo = _FakeAuditRepo()

    service = RagService(
        settings=RagSettings(retrieval_top_k=5, retrieval_min_score=0.01),
        embedding_provider=_FakeEmbedder(),
        chroma_collection=_FakeChromaCollection(["C1", "C2"]),
        bm25_index=bm25,
        chunk_repo=_FakeChunkRepo(chunks),
        manifest_repo=_FakeManifestRepo(),
        audit_repo=audit_repo,
        reranker=OptionalReranker(""),
    )

    result = service.retrieve("sulfato de magnésio pré-eclâmpsia grave")
    assert result.found is True
    assert result.hits[0].chunk_id == "C1"
    assert "o protocolo Manual de Gestação de Alto Risco, p. 118" in result.citations_text
    assert "transcrito automaticamente e revisado por Marina" in result.citations_text
    assert len(audit_repo.records) == 1
    assert audit_repo.records[0].manifest_id == "idx_test_1"
    assert audit_repo.records[0].fallback_triggered is False


def test_retrieve_returns_fallback_when_below_threshold():
    chunks = _sample_chunks()
    bm25 = InMemoryBm25Index()
    bm25.build(chunks)
    audit_repo = _FakeAuditRepo()

    service = RagService(
        settings=RagSettings(retrieval_top_k=5, retrieval_min_score=0.9),
        embedding_provider=_FakeEmbedder(),
        chroma_collection=_FakeChromaCollection(["C1"]),
        bm25_index=bm25,
        chunk_repo=_FakeChunkRepo(chunks),
        manifest_repo=_FakeManifestRepo(),
        audit_repo=audit_repo,
        reranker=OptionalReranker(""),
    )

    result = service.retrieve("protocolo inexistente")
    assert result.found is False
    assert result.hits == []
    assert result.fallback_message == NO_ORIENTATION_MESSAGE
    assert format_citations([]) == NO_ORIENTATION_MESSAGE
    assert audit_repo.records[0].fallback_triggered is True


def test_retrieve_rejects_out_of_domain_when_chroma_distances_exceed_limit():
    class _FarChromaCollection:
        def query(self, **kwargs):
            return {"ids": [["C1"]], "distances": [[0.57]]}

    chunks = _sample_chunks()
    bm25 = InMemoryBm25Index()
    bm25.build(chunks)
    audit_repo = _FakeAuditRepo()

    service = RagService(
        settings=RagSettings(
            retrieval_top_k=5,
            retrieval_min_score=0.015,
            chroma_max_distance=0.45,
        ),
        embedding_provider=_FakeEmbedder(),
        chroma_collection=_FarChromaCollection(),
        bm25_index=bm25,
        chunk_repo=_FakeChunkRepo(chunks),
        manifest_repo=_FakeManifestRepo(),
        audit_repo=audit_repo,
        reranker=OptionalReranker(""),
    )

    result = service.retrieve("sulfato firewall kubernetes")
    assert result.found is False
    assert result.fallback_message == NO_ORIENTATION_MESSAGE
    assert audit_repo.records[0].fallback_triggered is True
