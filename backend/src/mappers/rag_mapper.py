from models.database.rag import (
    RagAuditHit,
    RagChunkDocument,
    RagManifestDocument,
)
from models.rest.rag import ManifestResponse, RagHitResponse


def chunk_to_hit_response(chunk: RagChunkDocument, score: float) -> RagHitResponse:
    """Converte um `RagChunkDocument` do MongoDB em `RagHitResponse`."""
    return RagHitResponse(
        chunk_id=chunk.chunk_id,
        doc=chunk.doc,
        title=chunk.title,
        version=chunk.version,
        type=chunk.type,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        page_labels=chunk.page_labels,
        section_path=chunk.section_path,
        caption=chunk.caption,
        content=chunk.content,
        image_paths=chunk.image_paths,
        extraction_method=chunk.extraction_method,
        reviewed=chunk.reviewed,
        reviewed_by=chunk.reviewed_by,
        score=round(score, 6),
    )


def hit_to_audit_hit(hit: RagHitResponse) -> RagAuditHit:
    """Extrai os campos de auditoria obrigatórios (Seção 10 do PRD) de um hit."""
    return RagAuditHit(
        chunk_id=hit.chunk_id,
        doc=hit.doc,
        version=hit.version,
        extraction_method=hit.extraction_method,
        reviewed=hit.reviewed,
        page_labels=hit.page_labels,
        score=hit.score,
    )


def manifest_to_response(manifest: RagManifestDocument) -> ManifestResponse:
    """Converte `RagManifestDocument` para contrato HTTP `ManifestResponse`."""
    return ManifestResponse(
        manifest_id=manifest.manifest_id,
        created_at=manifest.created_at,
        active=manifest.active,
        embedding_model=manifest.embedding_model,
        chroma_collection=manifest.chroma_collection,
        chunks_sha256=manifest.chunks_sha256,
        total_chunks=manifest.total_chunks,
        counts_by_type=manifest.counts_by_type,
        documents=manifest.documents,
    )
