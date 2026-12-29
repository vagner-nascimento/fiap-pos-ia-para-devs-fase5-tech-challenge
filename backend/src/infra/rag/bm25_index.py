import re
import unicodedata
from collections.abc import Sequence

from rank_bm25 import BM25Okapi

from models.database.rag import RagChunkDocument

# Preserva termos com hífen, barras numéricas (150/95), decimais e unidades clínicas
TOKEN_RE = re.compile(r"[a-z0-9]+(?:[./-][a-z0-9]+)*", re.IGNORECASE)


def tokenize_clinical_pt(text: str) -> list[str]:
    """Tokenizador leve em PT-BR que preserva números, pressões e siglas clínicas."""
    normalized = unicodedata.normalize("NFKD", text.lower())
    without_accents = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return TOKEN_RE.findall(without_accents)


class InMemoryBm25Index:
    """Índice BM25 em memória construído a partir dos chunks persistidos no MongoDB."""

    def __init__(self) -> None:
        self._chunk_ids: list[str] = []
        self._bm25: BM25Okapi | None = None

    @property
    def is_empty(self) -> bool:
        return self._bm25 is None or not self._chunk_ids

    @property
    def size(self) -> int:
        return len(self._chunk_ids)

    def build(self, chunks: Sequence[RagChunkDocument]) -> int:
        """Constrói ou reconstrói o índice BM25 a partir de uma sequência de chunks."""
        if not chunks:
            self._chunk_ids = []
            self._bm25 = None
            return 0

        corpus_tokens = [tokenize_clinical_pt(chunk.text_for_index) for chunk in chunks]
        self._chunk_ids = [chunk.chunk_id for chunk in chunks]
        self._bm25 = BM25Okapi(corpus_tokens)
        return len(self._chunk_ids)

    def search(self, query: str, top_n: int = 18) -> list[tuple[str, float]]:
        """Retorna lista ordenada `(chunk_id, bm25_score)` para os `top_n` resultados."""
        if self._bm25 is None or not self._chunk_ids:
            return []
        query_tokens = tokenize_clinical_pt(query)
        if not query_tokens:
            return []
        scores = self._bm25.get_scores(query_tokens)
        ranked = sorted(
            ((cid, float(score)) for cid, score in zip(self._chunk_ids, scores, strict=True) if score > 0.0),
            key=lambda item: item[1],
            reverse=True,
        )
        return ranked[:top_n]
