from fastapi import APIRouter

from infra.database.mongodb_client import test_connection as test_mongo_connection
from infra.rag.chroma_client import test_chroma_connection
from models.rest.health import HealthResponse

router = APIRouter()


@router.get("/health", summary="Health check endpoint", tags=["Health"], response_model=HealthResponse)
def health() -> HealthResponse:
    """Health check endpoint to verify MongoDB and ChromaDB connectivity."""
    mongo_ok = test_mongo_connection()
    chroma_ok = test_chroma_connection()
    overall = "healthy" if (mongo_ok and chroma_ok) else "degraded"
    return HealthResponse(
        status=overall,
        database="healthy" if mongo_ok else "unhealthy",
        vector_store="healthy" if chroma_ok else "unhealthy",
    )
