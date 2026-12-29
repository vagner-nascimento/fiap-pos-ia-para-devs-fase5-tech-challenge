import logging
from typing import Any

import chromadb

from infra.rag.config import RagSettings, get_rag_settings

logger = logging.getLogger(__name__)
_client: Any | None = None


def create_chroma_client(settings: RagSettings | None = None) -> Any:
    """Cria cliente HTTP conectado ao container ChromaDB."""
    cfg = settings or get_rag_settings()
    return chromadb.HttpClient(host=cfg.chroma_host, port=cfg.chroma_port)


def get_chroma_client(settings: RagSettings | None = None) -> Any:
    """Retorna cliente ChromaDB compartilhado, validando heartbeat."""
    global _client
    if _client is None:
        cfg = settings or get_rag_settings()
        logger.info("Connecting to ChromaDB at %s:%s...", cfg.chroma_host, cfg.chroma_port)
        _client = create_chroma_client(cfg)
    _client.heartbeat()
    return _client


def get_chroma_collection(
    collection_name: str | None = None,
    settings: RagSettings | None = None,
) -> Any:
    """Obtém ou cria a collection vetorial configurada no ChromaDB."""
    cfg = settings or get_rag_settings()
    name = collection_name or cfg.chroma_collection
    client = get_chroma_client(cfg)
    return client.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine"},
    )


def reset_chroma_client() -> None:
    """Reseta o singleton do cliente ChromaDB (útil em testes)."""
    global _client
    _client = None


def test_chroma_connection(settings: RagSettings | None = None) -> bool:
    """Executa heartbeat no ChromaDB e retorna True quando disponível."""
    try:
        get_chroma_client(settings)
        logger.info("ChromaDB connection successful.")
        return True
    except Exception as error:
        logger.error("ChromaDB connection failed: %s", error)
        return False
