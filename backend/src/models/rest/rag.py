from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class RetrieveRequest(BaseModel):
    """Payload de consulta ao serviço RAG."""

    query: str = Field(..., min_length=2, description="Pergunta ou contexto clínico para busca.")
    k: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Quantidade máxima de trechos retornados (usa RETRIEVAL_TOP_K se omitido).",
    )
    doc_filter: str | None = Field(
        default=None,
        description="Filtro opcional pelo identificador do protocolo (doc_id).",
    )
    min_score: float | None = Field(
        default=None,
        ge=0.0,
        description="Sobrescrita opcional do limiar mínimo de relevância.",
    )


class RagHitResponse(BaseModel):
    """Trecho recuperado com metadados de proveniência, auditoria e citação."""

    chunk_id: str
    doc: str
    title: str
    version: str = "1.0"
    type: Literal["text", "table", "figure"]
    page_start: int
    page_end: int
    page_labels: list[str] = Field(default_factory=list)
    section_path: list[str] = Field(default_factory=list)
    caption: str | None = None
    content: str
    image_paths: list[str] = Field(default_factory=list)
    extraction_method: Literal["native", "vlm", "ocr"]
    reviewed: bool | Literal["auto"]
    reviewed_by: str | None = None
    score: float


class RetrieveResponse(BaseModel):
    """Resposta estruturada da busca híbrida no RAG."""

    trace_id: str = Field(..., description="Identificador único da consulta para auditoria.")
    query: str
    found: bool = Field(..., description="False quando nenhum trecho atinge o limiar mínimo.")
    fallback_message: str | None = Field(
        default=None,
        description="Mensagem padrão quando não há orientação acima do limiar.",
    )
    citations_text: str = Field(default="", description="Citações formatadas para o prompt/UI.")
    hits: list[RagHitResponse] = Field(default_factory=list)


class ManifestResponse(BaseModel):
    """Metadados do índice ativo atualmente carregado."""

    manifest_id: str
    created_at: datetime
    active: bool
    embedding_model: str
    chroma_collection: str
    chunks_sha256: str
    total_chunks: int
    counts_by_type: dict[str, int] = Field(default_factory=dict)
    documents: list[dict[str, Any]] = Field(default_factory=list)
