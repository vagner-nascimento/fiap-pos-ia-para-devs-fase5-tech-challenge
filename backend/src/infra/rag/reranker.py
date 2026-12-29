import logging

from infra.rag.config import RagSettings, get_rag_settings

logger = logging.getLogger(__name__)
_reranker_cache: dict[str, object] = {}


class OptionalReranker:
    """Reranker opcional (CrossEncoder CPU); atua como no-op quando não configurado."""

    def __init__(self, model_name: str = "") -> None:
        self.model_name = model_name.strip()

    @property
    def enabled(self) -> bool:
        return bool(self.model_name)

    def _get_model(self):
        if self.model_name not in _reranker_cache:
            from sentence_transformers import CrossEncoder

            logger.info("Loading CrossEncoder reranker %s on CPU...", self.model_name)
            _reranker_cache[self.model_name] = CrossEncoder(self.model_name, device="cpu")
        return _reranker_cache[self.model_name]

    def score_pairs(self, query: str, documents: list[str]) -> list[float]:
        """Calcula scores de relevância para pares `(query, documento)`."""
        if not self.enabled or not documents:
            return []
        model = self._get_model()
        pairs = [(query, doc) for doc in documents]
        scores = model.predict(pairs, show_progress_bar=False)
        return [float(s) for s in scores]


def get_reranker(settings: RagSettings | None = None) -> OptionalReranker:
    cfg = settings or get_rag_settings()
    return OptionalReranker(model_name=cfg.reranker_model)
