
from pymongo import DESCENDING
from pymongo.collection import Collection

from infra.database.mongodb_client import get_collection
from models.database.rag import RagAuditLogDocument


class RagAuditRepository:
    """Repositório imutável para logs de auditoria das consultas (`rag_audit_logs`)."""

    COLLECTION_NAME = "rag_audit_logs"

    def __init__(self, collection: Collection | None = None) -> None:
        self._collection = collection

    @property
    def collection(self) -> Collection:
        if self._collection is None:
            self._collection = get_collection(self.COLLECTION_NAME)
        return self._collection

    def ensure_indexes(self) -> None:
        self.collection.create_index([("trace_id", DESCENDING)])
        self.collection.create_index([("timestamp", DESCENDING)])

    def record(self, audit_log: RagAuditLogDocument) -> None:
        """Insere um novo registro de auditoria sem mutação de registros anteriores."""
        self.ensure_indexes()
        self.collection.insert_one(audit_log.model_dump(mode="json"))
