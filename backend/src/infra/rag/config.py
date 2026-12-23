from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RagSettings(BaseSettings):
    """Configurações da camada de ingestão e recuperação (RAG) via variáveis de ambiente."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    chroma_host: str = Field(default="localhost", description="Hostname do serviço ChromaDB.")
    chroma_port: int = Field(default=8000, ge=1, le=65535, description="Porta HTTP do ChromaDB.")
    chroma_collection: str = Field(
        default="guardia_protocolos",
        description="Nome da collection vetorial no ChromaDB.",
    )

    embedding_model: str = Field(
        default="BAAI/bge-m3",
        description="Identificador do modelo SentenceTransformer usado em CPU.",
    )
    reranker_model: str = Field(
        default="",
        description="Modelo opcional de CrossEncoder para reranking (vazio desabilita).",
    )

    rag_data_dir: Path = Field(
        default=Path("../data"),
        description="Diretório raiz de dados e artefatos intermediários da ingestão.",
    )
    rag_images_dir: Path = Field(
        default=Path("../data/diagnostico"),
        description="Diretório base para servir imagens de páginas e tabelas.",
    )

    retrieval_top_k: int = Field(
        default=6,
        ge=1,
        le=50,
        description="Quantidade padrão de chunks retornados pelo retriever híbrido.",
    )
    retrieval_min_score: float = Field(
        default=0.015,
        ge=0.0,
        description="Limiar mínimo de score (RRF/reranker) para considerar um trecho relevante.",
    )
    chroma_max_distance: float = Field(
        default=0.45,
        ge=0.0,
        le=2.0,
        description="Distância cosseno máxima aceita no ChromaDB (calibrada na F8 para filtrar consultas fora do domínio).",
    )
    rrf_k: int = Field(
        default=60,
        ge=1,
        description="Constante k do Reciprocal Rank Fusion.",
    )

    llm_provider: str = Field(default="gemini", description="Provedor padrão de LLM texto.")
    llm_model: str = Field(default="gemini-3.5-flash", description="Modelo padrão de LLM texto.")
    vlm_provider: str = Field(default="gemini", description="Provedor padrão de VLM (visão).")
    vlm_model: str = Field(default="gemini-3.5-flash-lite", description="Modelo padrão de VLM.")

    google_api_key: str = Field(default="", description="Chave da API Google AI Studio (Gemini).")
    groq_api_key: str = Field(default="", description="Chave da API Groq.")
    openai_api_key: str = Field(
        default="",
        description="Chave para provedor compatível com OpenAI (OpenRouter/Mistral/OpenAI).",
    )
    openai_base_url: str = Field(
        default="",
        description="Base URL opcional para clientes compatíveis com API OpenAI.",
    )
    llm_fallback_providers: str = Field(
        default="groq,openrouter",
        description="Lista separada por vírgulas com ordem de failover de provedores.",
    )
    vlm_max_rpm: int = Field(
        default=10,
        ge=1,
        description="Limite de requisições por minuto ao provedor VLM.",
    )
    random_seed: int = Field(
        default=42,
        description="Semente fixa para reprodutibilidade.",
    )

    @property
    def fallback_provider_list(self) -> list[str]:
        """Retorna lista ordenada de provedores de fallback configurados."""
        return [item.strip() for item in self.llm_fallback_providers.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_rag_settings() -> RagSettings:
    """Retorna instância cacheada das configurações de RAG."""
    return RagSettings()
