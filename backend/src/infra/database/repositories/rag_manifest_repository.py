
from pymongo import ASCENDING, DESCENDING
from pymongo.collection import Collection

from infra.database.mongodb_client import get_collection
from models.database.rag import RagManifestDocument


class RagManifestRepository:
    """Repositório para versões do índice na collection `rag_manifests`."""

    COLLECTION_NAME = "rag_manifests"

    def __init__(self, collection: Collection | None = None) -> None:
        self._collection = collection

    @property
    def collection(self) -> Collection:
        if self._collection is None:
            self._collection = get_collection(self.COLLECTION_NAME)
        return self._collection

    def ensure_indexes(self) -> None:
        self.collection.create_index([("manifest_id", ASCENDING)], unique=True)
        self.collection.create_index([("active", ASCENDING), ("created_at", DESCENDING)])

    def save_active(self, manifest: RagManifestDocument) -> RagManifestDocument:
        """Desativa manifestos anteriores e grava o novo manifesto ativo."""
        self.ensure_indexes()
        self.collection.update_many({"active": True}, {"$set": {"active": False}})
        payload = manifest.model_dump(mode="json")
        payload["active"] = True
        self.collection.replace_one({"manifest_id": manifest.manifest_id}, payload, upsert=True)
        return manifest

    def get_active(self) -> RagManifestDocument | None:
        """Retorna o manifesto atualmente ativo ou None se ainda não houver ingestão."""
        doc = self.collection.find_one({"active": True}, {"_id": 0}, sort=[("created_at", -1)])
        return RagManifestDocument(**doc) if doc else None
