
from pymongo import ASCENDING, ReplaceOne
from pymongo.collection import Collection

from infra.database.mongodb_client import get_collection
from models.database.rag import RagReviewItemDocument


class RagReviewRepository:
    """Repositório para decisões de revisão humana (`rag_review_items`)."""

    COLLECTION_NAME = "rag_review_items"

    def __init__(self, collection: Collection | None = None) -> None:
        self._collection = collection

    @property
    def collection(self) -> Collection:
        if self._collection is None:
            self._collection = get_collection(self.COLLECTION_NAME)
        return self._collection

    def ensure_indexes(self) -> None:
        self.collection.create_index([("block_id", ASCENDING)], unique=True)
        self.collection.create_index([("doc", ASCENDING), ("status", ASCENDING)])

    def upsert_many(self, items: list[RagReviewItemDocument]) -> int:
        """Persiste ou atualiza decisões de revisão humana no MongoDB."""
        if not items:
            return 0
        self.ensure_indexes()
        ops = [
            ReplaceOne(
                {"block_id": item.block_id},
                item.model_dump(mode="json"),
                upsert=True,
            )
            for item in items
        ]
        result = self.collection.bulk_write(ops, ordered=False)
        return int(result.upserted_count + result.modified_count)

    def find_by_block_ids(self, block_ids: list[str]) -> dict[str, RagReviewItemDocument]:
        if not block_ids:
            return {}
        docs = self.collection.find({"block_id": {"$in": block_ids}}, {"_id": 0})
        return {doc["block_id"]: RagReviewItemDocument(**doc) for doc in docs}

    def list_pending(self, doc_filter: str | None = None) -> list[RagReviewItemDocument]:
        query: dict[str, object] = {"status": "pending"}
        if doc_filter:
            query["doc"] = doc_filter
        docs = self.collection.find(query, {"_id": 0})
        return [RagReviewItemDocument(**doc) for doc in docs]
