import pytest

from infra.rag.chroma_client import reset_chroma_client
from infra.rag.config import get_rag_settings
from services.rag_service import reset_rag_service


@pytest.fixture(autouse=True)
def reset_singletons():
    """Garante isolamento entre testes limpando caches e singletons."""
    get_rag_settings.cache_clear()
    reset_chroma_client()
    reset_rag_service()
    yield
    get_rag_settings.cache_clear()
    reset_chroma_client()
    reset_rag_service()
