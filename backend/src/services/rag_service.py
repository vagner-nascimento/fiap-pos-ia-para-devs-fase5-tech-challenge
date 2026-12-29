import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from infra.database.repositories.rag_audit_repository import RagAuditRepository
from infra.database.repositories.rag_chunk_repository import RagChunkRepository
from infra.database.repositories.rag_manifest_repository import RagManifestRepository
from infra.rag.bm25_index import InMemoryBm25Index
from infra.rag.chroma_client import get_chroma_collection
from infra.rag.config import RagSettings, get_rag_settings
from infra.rag.embeddings import EmbeddingProvider, get_embedding_provider
from infra.rag.reranker import OptionalReranker, get_reranker
from mappers.rag_mapper import chunk_to_hit_response, hit_to_audit_hit
from models.database.rag import RagAuditLogDocument, RagChunkDocument, RagManifestDocument
from models.rest.rag import RagHitResponse

logger = logging.getLogger(__name__)
NO_ORIENTATION_MESSAGE = "não encontrei orientação na base"

# Alias público para consumo pelo nó "Consultar protocolos" do LangGraph
Hit = RagHitResponse


@dataclass
class RetrieveResult:
    """Resultado completo da consulta híbrida para LangGraph e API REST."""

    trace_id: str
    query: str
    found: bool
    hits: list[Hit]
    citations_text: str
    fallback_message: str | None = None


def format_citations(hits: list[Hit]) -> str:
    """Formata hits recuperados em citações literais auditáveis (Seção 10 do PRD)."""
    if not hits:
        return NO_ORIENTATION_MESSAGE

    formatted: list[str] = []
    for hit in hits:
        pages_str = ", ".join(hit.page_labels) if hit.page_labels else str(hit.page_start)
        section_str = f" — {' > '.join(hit.section_path)}" if hit.section_path else ""
        header = f"o protocolo {hit.title}, p. {pages_str}{section_str}, indica:"
        if hit.extraction_method == "vlm":
            reviewer = hit.reviewed_by or "revisor não informado"
            header += f" [transcrito automaticamente e revisado por {reviewer}]"
        formatted.append(f"{header}\n{hit.content}")
    return "\n\n---\n\n".join(formatted)


def reciprocal_rank_fusion(
    vector_ranked_ids: list[str],
    bm25_ranked_ids: list[str],
    rrf_k: int = 60,
) -> list[tuple[str, float]]:
    """Combina rankings vetorial e lexical via Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = {}
    for rank, chunk_id in enumerate(vector_ranked_ids, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
    for rank, chunk_id in enumerate(bm25_ranked_ids, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


class RagService:
    """Serviço de recuperação híbrida, guardrails e auditoria da Guardiã AI."""

    def __init__(
        self,
        settings: RagSettings | None = None,
        embedding_provider: EmbeddingProvider | None = None,
        chroma_collection: Any | None = None,
        bm25_index: InMemoryBm25Index | None = None,
        chunk_repo: RagChunkRepository | None = None,
        manifest_repo: RagManifestRepository | None = None,
        audit_repo: RagAuditRepository | None = None,
        reranker: OptionalReranker | None = None,
    ) -> None:
        self.settings = settings or get_rag_settings()
        self.embedding_provider = embedding_provider or get_embedding_provider(self.settings)
        self._chroma_collection = chroma_collection
        self.bm25_index = bm25_index or InMemoryBm25Index()
        self.chunk_repo = chunk_repo or RagChunkRepository()
        self.manifest_repo = manifest_repo or RagManifestRepository()
        self.audit_repo = audit_repo or RagAuditRepository()
        self.reranker = reranker or get_reranker(self.settings)

    def _get_chroma_collection(self) -> Any:
        if self._chroma_collection is None:
            self._chroma_collection = get_chroma_collection(settings=self.settings)
        return self._chroma_collection

    def refresh_bm25_index(self) -> int:
        """Carrega ou recarrega o índice BM25 em memória a partir de `rag_chunks` no MongoDB."""
        chunks = self.chunk_repo.list_all()
        count = self.bm25_index.build(chunks)
        logger.info("BM25 em memória carregado com %d chunk(s).", count)
        return count

    def get_active_manifest(self) -> RagManifestDocument | None:
        """Retorna o manifesto atualmente ativo no MongoDB."""
        return self.manifest_repo.get_active()

    def _vector_search(
        self,
        query: str,
        top_n: int,
        doc_filter: str | None,
    ) -> list[str]:
        collection = self._get_chroma_collection()
        query_vec = self.embedding_provider.embed_query(query)
        kwargs: dict[str, Any] = {
            "query_embeddings": [query_vec],
            "n_results": top_n,
            "include": ["distances"],
        }
        if doc_filter:
            kwargs["where"] = {"doc": doc_filter}
        result = collection.query(**kwargs)
        ids_nested = result.get("ids") or []
        if not ids_nested:
            return []
        ids = list(ids_nested[0])
        dists_nested = result.get("distances") or []
        if dists_nested and len(dists_nested[0]) == len(ids):
            max_dist = self.settings.chroma_max_distance
            return [
                cid
                for cid, dist in zip(ids, dists_nested[0], strict=True)
                if float(dist) <= max_dist
            ]
        return ids

    def _bm25_search(
        self,
        query: str,
        top_n: int,
        doc_filter: str | None,
        chunks_cache: dict[str, RagChunkDocument] | None = None,
    ) -> list[str]:
        if self.bm25_index.is_empty:
            self.refresh_bm25_index()
        if self.bm25_index.is_empty:
            return []
        raw_hits = self.bm25_index.search(query, top_n=top_n * 2 if doc_filter else top_n)
        if not doc_filter:
            return [cid for cid, _ in raw_hits[:top_n]]

        candidate_ids = [cid for cid, _ in raw_hits]
        fetched = chunks_cache if chunks_cache is not None else self.chunk_repo.find_by_ids(candidate_ids)
        return [cid for cid in candidate_ids if cid in fetched and fetched[cid].doc == doc_filter][:top_n]

    def retrieve(
        self,
        query: str,
        k: int | None = None,
        doc_filter: str | None = None,
        min_score: float | None = None,
        mode: str = "hybrid_rrf",
    ) -> RetrieveResult:
        """Executa busca híbrida (ou vetorial/BM25 isolada na avaliação) com auditoria."""
        started = time.perf_counter()
        top_k = k or self.settings.retrieval_top_k
        threshold = min_score if min_score is not None else self.settings.retrieval_min_score
        candidate_n = max(top_k * 3, 12)
        trace_id = str(uuid.uuid4())

        vector_ids: list[str] = []
        bm25_ids: list[str] = []
        vector_ok = False

        if mode in ("hybrid_rrf", "vector_only"):
            try:
                vector_ids = self._vector_search(query, top_n=candidate_n, doc_filter=doc_filter)
                vector_ok = True
            except Exception as exc:
                logger.warning("Busca vetorial indisponível (%s); prosseguindo com BM25.", exc)

        if mode in ("hybrid_rrf", "bm25_only"):
            bm25_ids = self._bm25_search(query, top_n=candidate_n, doc_filter=doc_filter)

        if mode == "vector_only":
            fused = [(cid, 1.0 / (self.settings.rrf_k + idx)) for idx, cid in enumerate(vector_ids, start=1)]
        elif mode == "bm25_only":
            fused = [(cid, 1.0 / (self.settings.rrf_k + idx)) for idx, cid in enumerate(bm25_ids, start=1)]
        elif vector_ok and not vector_ids:
            # Nenhum trecho passou no corte semântico (consulta fora do domínio)
            fused = []
        else:
            fused = reciprocal_rank_fusion(vector_ids, bm25_ids, rrf_k=self.settings.rrf_k)

        candidate_ids = [cid for cid, _ in fused[:candidate_n]]
        chunks_by_id = self.chunk_repo.find_by_ids(candidate_ids)

        ordered_pairs: list[tuple[RagChunkDocument, float]] = []
        for cid, score in fused[:candidate_n]:
            chunk = chunks_by_id.get(cid)
            if chunk is None:
                continue
            if doc_filter and chunk.doc != doc_filter:
                continue
            # Defesa em profundidade do gate IN-13 na leitura
            if chunk.extraction_method == "vlm" and chunk.reviewed is not True:
                continue
            ordered_pairs.append((chunk, score))

        if self.reranker.enabled and ordered_pairs:
            rerank_scores = self.reranker.score_pairs(
                query,
                [chunk.text_for_index for chunk, _ in ordered_pairs],
            )
            ordered_pairs = sorted(
                ((chunk, r_score) for (chunk, _), r_score in zip(ordered_pairs, rerank_scores, strict=True)),
                key=lambda item: item[1],
                reverse=True,
            )

        filtered_hits = [
            chunk_to_hit_response(chunk, score)
            for chunk, score in ordered_pairs
            if score >= threshold
        ][:top_k]

        found = len(filtered_hits) > 0
        fallback_message = None if found else NO_ORIENTATION_MESSAGE
        citations_text = format_citations(filtered_hits) if found else NO_ORIENTATION_MESSAGE

        manifest_id: str | None = None
        try:
            active_manifest = self.manifest_repo.get_active()
            manifest_id = active_manifest.manifest_id if active_manifest else None
        except Exception as exc:
            logger.warning("Não foi possível consultar manifesto ativo para auditoria: %s", exc)

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        audit_doc = RagAuditLogDocument(
            trace_id=trace_id,
            query=query,
            k=top_k,
            doc_filter=doc_filter,
            manifest_id=manifest_id,
            hits=[hit_to_audit_hit(hit) for hit in filtered_hits],
            fallback_triggered=not found,
            latency_ms=latency_ms,
        )
        try:
            self.audit_repo.record(audit_doc)
        except Exception as exc:
            logger.error("Falha ao gravar log de auditoria %s: %s", trace_id, exc)

        return RetrieveResult(
            trace_id=trace_id,
            query=query,
            found=found,
            hits=filtered_hits,
            citations_text=citations_text,
            fallback_message=fallback_message,
        )


_default_service: RagService | None = None


def get_rag_service() -> RagService:
    """Retorna singleton compartilhado do serviço RAG."""
    global _default_service
    if _default_service is None:
        _default_service = RagService()
    return _default_service


def reset_rag_service() -> None:
    """Reseta singleton do serviço RAG (útil em testes)."""
    global _default_service
    _default_service = None


def retrieve(
    query: str,
    k: int | None = None,
    doc_filter: str | None = None,
    min_score: float | None = None,
) -> list[Hit]:
    """Função de alto nível compatível com o nó 'Consultar protocolos' do LangGraph."""
    result = get_rag_service().retrieve(
        query=query,
        k=k,
        doc_filter=doc_filter,
        min_score=min_score,
    )
    return result.hits
