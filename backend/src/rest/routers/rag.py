from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse

from infra.rag.config import get_rag_settings
from mappers.rag_mapper import manifest_to_response
from models.rest.rag import ManifestResponse, RetrieveRequest, RetrieveResponse
from services.rag_service import RagService, get_rag_service

router = APIRouter(prefix="/rag", tags=["RAG"])


@router.post(
    "/retrieve",
    summary="Consulta híbrida na base de protocolos médicos",
    response_model=RetrieveResponse,
)
def retrieve_protocols(
    payload: RetrieveRequest,
    service: RagService = Depends(get_rag_service),
) -> RetrieveResponse:
    """Executa busca híbrida (ChromaDB + BM25 + RRF) e retorna trechos com citações."""
    result = service.retrieve(
        query=payload.query,
        k=payload.k,
        doc_filter=payload.doc_filter,
        min_score=payload.min_score,
    )
    return RetrieveResponse(
        trace_id=result.trace_id,
        query=result.query,
        found=result.found,
        fallback_message=result.fallback_message,
        citations_text=result.citations_text,
        hits=result.hits,
    )


@router.get(
    "/manifest",
    summary="Retorna o manifesto ativo do índice RAG",
    response_model=ManifestResponse,
)
def get_active_manifest(service: RagService = Depends(get_rag_service)) -> ManifestResponse:
    """Retorna metadados e versões dos documentos indexados no manifesto ativo."""
    manifest = service.get_active_manifest()
    if manifest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nenhum manifesto ativo encontrado. Execute o serviço de ingestão primeiro.",
        )
    return manifest_to_response(manifest)


@router.get(
    "/images/{image_path:path}",
    summary="Serve imagem original de página, tabela ou fluxograma",
)
def get_rag_image(image_path: str) -> FileResponse:
    """Serve imagens dentro de RAG_IMAGES_DIR bloqueando tentativas de path traversal."""
    decoded = unquote(image_path).replace("\\", "/").lstrip("/")
    rel = Path(decoded)
    if not decoded or ".." in rel.parts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Caminho de imagem inválido.",
        )

    base_dir = get_rag_settings().rag_images_dir.resolve()
    target = (base_dir / rel).resolve()
    if not target.is_relative_to(base_dir):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso negado fora do diretório de imagens.",
        )
    if not target.exists() or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Imagem não encontrada.",
        )
    return FileResponse(target)
