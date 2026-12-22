from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ingest.mermaid import sanitize_flow_mermaid

BlockType = Literal[
    "text",
    "title",
    "table",
    "figure",
    "caption",
    "list_item",
    "page_header",
    "page_footer",
]
ExtractionMethod = Literal["native", "vlm", "ocr"]


class BlockRecord(BaseModel):
    """Contrato de bloco (Seção 7.1 do PRD), compatível com `filtro_blocos.py`."""

    doc: str
    block_id: str
    page: int = Field(..., ge=1)
    page_end: int | None = Field(default=None, ge=1)
    page_label: str = Field(default="")
    page_labels: list[str] = Field(default_factory=list)
    type: BlockType
    level: int | None = None
    text: str = ""
    table_markdown: str | None = None
    caption: str | None = None
    source_note: str | None = None
    bbox: list[float] | None = None
    section_path: list[str] = Field(default_factory=list)
    image_path: str | None = None
    image_paths: list[str] = Field(default_factory=list)
    extraction_method: ExtractionMethod = "native"
    rotation_applied: int = 0
    confidence: float | None = None
    vlm_confidence: float | None = None
    flow_mermaid: str | None = None
    flow_steps: list[str] = Field(default_factory=list)
    description: str | None = None
    row_count: int | None = None
    reviewed: bool | Literal["auto"] = False
    reviewed_by: str | None = None
    flags: list[str] = Field(default_factory=list)


class ChunkRecord(BaseModel):
    """Contrato de chunk (Seção 7.2 do PRD)."""

    chunk_id: str
    doc: str
    title: str
    institution: str = "Ministério da Saúde"
    year: int | None = None
    version: str = "1.0"
    source_url: str | None = None
    type: Literal["text", "table", "figure"]
    page_start: int = Field(..., ge=1)
    page_end: int = Field(..., ge=1)
    page_labels: list[str] = Field(default_factory=list)
    section_path: list[str] = Field(default_factory=list)
    caption: str | None = None
    text_for_index: str
    content: str
    image_paths: list[str] = Field(default_factory=list)
    extraction_method: ExtractionMethod = "native"
    reviewed: bool | Literal["auto"] = False
    reviewed_by: str | None = None
    rotation_applied: int = 0
    row_count: int | None = None


class VlmClassifyResult(BaseModel):
    """Saída validada da Chamada 1 do VLM (classificação + orientação)."""

    category: Literal["fluxograma", "tabela", "decorativa", "outra"]
    orientation_deg: Literal[0, 90, 180, 270] = 0
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    reason: str = ""


class VlmTableResult(BaseModel):
    """Saída validada da Chamada 2 do VLM para tabela-imagem."""

    caption: str | None = None
    table_markdown: str
    source_note: str | None = None
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class VlmFlowchartResult(BaseModel):
    """Saída validada da Chamada 2 do VLM para fluxograma."""

    caption: str | None = None
    flow_mermaid: str
    flow_steps: list[str] = Field(default_factory=list)
    description: str
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)

    @field_validator("flow_mermaid")
    @classmethod
    def _validate_and_sanitize_flow_mermaid(cls, value: str) -> str:
        return sanitize_flow_mermaid(value)
