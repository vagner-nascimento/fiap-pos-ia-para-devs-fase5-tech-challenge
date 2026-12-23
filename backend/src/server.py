import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from infra.database.mongodb_client import test_connection as test_db_connection
from infra.rag.chroma_client import test_chroma_connection
from observability.logger import configure_logger
from rest.routers import regiter_routes
from services.rag_service import get_rag_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for FastAPI application."""
    configure_logger()
    if not test_db_connection():
        raise RuntimeError("Failed to connect to MongoDB")

    if not test_chroma_connection():
        logger.warning("ChromaDB unavailable at startup; vector search will retry on demand.")

    try:
        loaded = get_rag_service().refresh_bm25_index()
        logger.info("RAG startup ready with %d chunk(s) in BM25 memory index.", loaded)
    except Exception as exc:
        logger.warning("Could not preload BM25 index at startup: %s", exc)

    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="FIAP POS IA - Guardiã AI Backend",
        version="0.2.0",
        lifespan=lifespan,
    )
    api_app = FastAPI()
    regiter_routes(api_app)
    app.mount("/api", api_app)

    return app
