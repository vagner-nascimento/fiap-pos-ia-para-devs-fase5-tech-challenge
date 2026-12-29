from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class RagChunkDocument(BaseModel):
    """Documento armazenado na collection `rag_chunks` do MongoDB."""

    chunk_id: str = Field(..., description="Identificador único e determinístico do chunk.")
    doc: str = Field(..., description="Identificador do documento oficial (doc_id).")
    title: str = Field(..., description="Título oficial do protocolo.")
    institution: str = Field(default="Ministério da Saúde")
    year: int | None = Field(default=None)
    version: str = Field(default="1.0")
    source_url: str | None = Field(default=None)
    type: Literal["text", "table", "figure"] = Field(..., description="Tipo semântico do chunk.")
    page_start: int = Field(..., ge=1, description="Índice inicial no PDF (base 1).")
    page_end: int = Field(..., ge=1, description="Índice final no PDF (base 1).")
    page_labels: list[str] = Field(
        default_factory=list,
        description="Rótulos impressos das páginas para citação na UI.",
    )
    section_path: list[str] = Field(default_factory=list)
    caption: str | None = Field(default=None)
    text_for_index: str = Field(..., description="Texto derivado indexado no BM25 e ChromaDB.")
    content: str = Field(..., description="Conteúdo completo enviado à LLM.")
    image_paths: list[str] = Field(
        default_factory=list,
        description="Caminhos relativos a RAG_IMAGES_DIR servidos pela API.",
    )
    extraction_method: Literal["native", "vlm", "ocr"] = Field(default="native")
    reviewed: bool | Literal["auto"] = Field(default=False)
    reviewed_by: str | None = Field(default=None)
    rotation_applied: int = Field(default=0)
    row_count: int | None = Field(default=None)
    manifest_id: str | None = Field(default=None)


class RagManifestDocument(BaseModel):
    """Documento de versão de índice armazenado na collection `rag_manifests`."""

    manifest_id: str = Field(..., description="Identificador único da versão do índice.")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    active: bool = Field(default=True)
    embedding_model: str = Field(...)
    chroma_collection: str = Field(...)
    chunks_sha256: str = Field(...)
    documents: list[dict[str, Any]] = Field(default_factory=list)
    total_chunks: int = Field(default=0, ge=0)
    counts_by_type: dict[str, int] = Field(default_factory=dict)


class RagReviewItemDocument(BaseModel):
    """Decisão humana de revisão armazenada na collection `rag_review_items`."""

    block_id: str = Field(...)
    doc: str = Field(...)
    page: int = Field(..., ge=1)
    page_label: str = Field(default="")
    type: str = Field(...)
    extraction_method: Literal["native", "vlm", "ocr"] = Field(...)
    is_dosage: bool = Field(default=False)
    divergence_alert: bool = Field(default=False)
    status: Literal["pending", "approved", "corrected", "rejected"] = Field(default="pending")
    reviewed_by: str | None = Field(default=None)
    reviewed_at: datetime | None = Field(default=None)
    corrected_content: str | None = Field(default=None)
    notes: str | None = Field(default=None)


class RagAuditHit(BaseModel):
    """Registro resumido de cada chunk recuperado em uma consulta."""

    chunk_id: str
    doc: str
    version: str = "1.0"
    extraction_method: str
    reviewed: bool | Literal["auto"]
    page_labels: list[str] = Field(default_factory=list)
    score: float


class RagAuditLogDocument(BaseModel):
    """Log imutável de auditoria armazenado na collection `rag_audit_logs`."""

    trace_id: str = Field(...)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    query: str = Field(...)
    k: int = Field(..., ge=1)
    doc_filter: str | None = Field(default=None)
    manifest_id: str | None = Field(default=None)
    hits: list[RagAuditHit] = Field(default_factory=list)
    fallback_triggered: bool = Field(default=False)
    latency_ms: float = Field(default=0.0, ge=0.0)
