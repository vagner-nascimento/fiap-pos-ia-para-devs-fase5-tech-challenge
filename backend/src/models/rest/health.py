from datetime import datetime

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Response model for the health check endpoint."""

    status: str = Field(default="healthy", description="The overall health status of the service.")
    timestamp: str = Field(
        default_factory=lambda: datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        description="The timestamp of the health check.",
    )
    database: str = Field(description="The status of the MongoDB connection.")
    vector_store: str = Field(
        default="unknown",
        description="The status of the ChromaDB vector store connection.",
    )
