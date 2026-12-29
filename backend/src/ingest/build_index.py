import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from infra.database.repositories.rag_chunk_repository import RagChunkRepository
from infra.database.repositories.rag_manifest_repository import RagManifestRepository
from infra.rag.chroma_client import get_chroma_collection
from infra.rag.config import RagSettings, get_rag_settings
from infra.rag.embeddings import EmbeddingProvider, get_embedding_provider
from ingest.catalog import resolve_pdf_paths
from ingest.chunk import read_chunks_jsonl
from ingest.schemas import ChunkRecord
from models.database.rag import RagChunkDocument, RagManifestDocument


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_index_from_chunks(
    chunks_path: Path,
    manifest_out_path: Path,
    settings: RagSettings | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    chroma_collection: Any | None = None,
    chunk_repo: RagChunkRepository | None = None,
    manifest_repo: RagManifestRepository | None = None,
    batch_size: int = 32,
) -> RagManifestDocument:
    """Indexa `chunks.jsonl` no container ChromaDB e persiste chunks + manifesto no MongoDB."""
    cfg = settings or get_rag_settings()
    chunks: list[ChunkRecord] = read_chunks_jsonl(chunks_path)
    if not chunks:
        raise ValueError(f"Nenhum chunk encontrado em {chunks_path} para indexação.")

    # Verificação adicional do gate IN-13 antes de gravar nos bancos
    for ch in chunks:
        if (ch.extraction_method == "vlm") and ch.reviewed is not True:
            raise ValueError(f"Violação do gate IN-13 no chunk VLM {ch.chunk_id} (reviewed={ch.reviewed}).")

    chunks_sha256 = _sha256_file(chunks_path)
    now = datetime.now(UTC)
    manifest_id = f"idx_{now.strftime('%Y%m%d_%H%M%S')}_{chunks_sha256[:8]}"

    provider = embedding_provider or get_embedding_provider(cfg)
    collection = chroma_collection if chroma_collection is not None else get_chroma_collection(settings=cfg)
    c_repo = chunk_repo or RagChunkRepository()
    m_repo = manifest_repo or RagManifestRepository()

    # Upsert no ChromaDB em lotes
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        texts = [c.text_for_index for c in batch]
        vectors = provider.embed_documents(texts, batch_size=batch_size)
        ids = [c.chunk_id for c in batch]
        metadatas = [
            {
                "doc": c.doc,
                "type": c.type,
                "page_start": int(c.page_start),
                "page_end": int(c.page_end),
                "extraction_method": c.extraction_method,
                "reviewed": str(c.reviewed),
                "manifest_id": manifest_id,
            }
            for c in batch
        ]
        collection.upsert(ids=ids, documents=texts, embeddings=vectors, metadatas=metadatas)

    # Upsert idempotente no MongoDB
    mongo_chunks = [
        RagChunkDocument(**c.model_dump(mode="python"), manifest_id=manifest_id) for c in chunks
    ]
    c_repo.upsert_many(mongo_chunks)
    c_repo.delete_not_in({c.chunk_id for c in chunks})

    doc_entries: list[dict[str, Any]] = []
    for proto_doc, pdf_path in resolve_pdf_paths(cfg.rag_data_dir):
        doc_entries.append(
            {
                "doc_id": proto_doc.doc_id,
                "title": proto_doc.title,
                "year": proto_doc.year,
                "version": proto_doc.version,
                "filename": proto_doc.filename,
                "sha256": _sha256_file(pdf_path),
            }
        )

    counts_by_type = dict(Counter(c.type for c in chunks))
    manifest = RagManifestDocument(
        manifest_id=manifest_id,
        created_at=now,
        active=True,
        embedding_model=cfg.embedding_model,
        chroma_collection=cfg.chroma_collection,
        chunks_sha256=chunks_sha256,
        documents=doc_entries,
        total_chunks=len(chunks),
        counts_by_type=counts_by_type,
    )
    m_repo.save_active(manifest)

    manifest_out_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_out_path.write_text(
        json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest
