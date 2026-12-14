
from pymongo import ASCENDING, ReplaceOne
from pymongo.collection import Collection

from infra.database.mongodb_client import get_collection
from models.database.rag import RagChunkDocument


class RagChunkRepository:
    """Repositório para persistência e leitura de chunks na collection `rag_chunks`."""

    COLLECTION_NAME = "rag_chunks"

    def __init__(self, collection: Collection | None = None) -> None:
        self._collection = collection

    @property
    def collection(self) -> Collection:
        if self._collection is None:
            self._collection = get_collection(self.COLLECTION_NAME)
        return self._collection

    def ensure_indexes(self) -> None:
        """Cria índices necessários na collection `rag_chunks`."""
        self.collection.create_index([("chunk_id", ASCENDING)], unique=True)
        self.collection.create_index([("doc", ASCENDING), ("type", ASCENDING)])

    def upsert_many(self, chunks: list[RagChunkDocument]) -> int:
        """Executa upsert em lote de chunks indexáveis."""
        if not chunks:
            return 0
        self.ensure_indexes()
        ops = [
            ReplaceOne(
                {"chunk_id": chunk.chunk_id},
                chunk.model_dump(mode="json"),
                upsert=True,
            )
            for chunk in chunks
        ]
        result = self.collection.bulk_write(ops, ordered=False)
        return int(result.upserted_count + result.modified_count)

    def delete_not_in(self, active_chunk_ids: set[str]) -> int:
        """Remove chunks obsoletos que não pertencem à versão atual."""
        if not active_chunk_ids:
            return 0
        result = self.collection.delete_many({"chunk_id": {"$nin": sorted(active_chunk_ids)}})
        return int(result.deleted_count)

    def find_by_ids(self, chunk_ids: list[str]) -> dict[str, RagChunkDocument]:
        """Recupera chunks pelo conjunto de `chunk_id` preservando lookup O(1)."""
        if not chunk_ids:
            return {}
        docs = self.collection.find({"chunk_id": {"$in": chunk_ids}}, {"_id": 0})
        return {doc["chunk_id"]: RagChunkDocument(**doc) for doc in docs}

    def list_all(self, doc_filter: str | None = None) -> list[RagChunkDocument]:
        """Lista todos os chunks (opcionalmente filtrando por documento)."""
        query = {"doc": doc_filter} if doc_filter else {}
        docs = self.collection.find(query, {"_id": 0})
        return [RagChunkDocument(**doc) for doc in docs]
