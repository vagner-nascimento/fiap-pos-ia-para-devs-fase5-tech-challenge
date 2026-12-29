import logging

import torch

from infra.rag.config import RagSettings, get_rag_settings

logger = logging.getLogger(__name__)
_model_cache: dict[str, object] = {}


def set_deterministic_seed(seed: int = 42) -> None:
    """Fixa sementes para execução reproduzível em CPU."""
    torch.manual_seed(seed)


class EmbeddingProvider:
    """Provedor lazy de embeddings SentenceTransformer rodando exclusivamente em CPU."""

    def __init__(self, model_name: str | None = None, seed: int | None = None) -> None:
        cfg = get_rag_settings()
        self.model_name = model_name or cfg.embedding_model
        self.seed = seed if seed is not None else cfg.random_seed

    def _get_model(self):
        if self.model_name not in _model_cache:
            from sentence_transformers import SentenceTransformer

            set_deterministic_seed(self.seed)
            logger.info("Loading embedding model %s on CPU...", self.model_name)
            _model_cache[self.model_name] = SentenceTransformer(self.model_name, device="cpu")
        return _model_cache[self.model_name]

    def _prepare_texts(self, texts: list[str], is_query: bool) -> list[str]:
        if "e5" in self.model_name.lower():
            prefix = "query: " if is_query else "passage: "
            return [f"{prefix}{text}" for text in texts]
        return texts

    def embed_documents(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        """Gera embeddings normalizados para uma lista de documentos."""
        if not texts:
            return []
        model = self._get_model()
        prepared = self._prepare_texts(texts, is_query=False)
        vectors = model.encode(
            prepared,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [vec.tolist() for vec in vectors]

    def embed_query(self, query: str) -> list[float]:
        """Gera embedding normalizado para uma consulta de busca."""
        model = self._get_model()
        prepared = self._prepare_texts([query], is_query=True)
        vectors = model.encode(
            prepared,
            batch_size=1,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vectors[0].tolist()


def get_embedding_provider(settings: RagSettings | None = None) -> EmbeddingProvider:
    cfg = settings or get_rag_settings()
    return EmbeddingProvider(model_name=cfg.embedding_model, seed=cfg.random_seed)
