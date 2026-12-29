# ADR-0002: Separação entre container `backend` enxuto e serviço `ingest` por profile

- **Status:** Aceito
- **Data:** 2026-12-14

## Contexto

O pipeline de ingestão de PDFs utiliza bibliotecas pesadas (`docling`, `pymupdf`, `opencv-python-headless`, `rapidocr`, `pandas`) e realiza chamadas a VLMs externas. Incluir essas dependências no container principal `backend` aumentaria significativamente o tamanho da imagem e o tempo de inicialização da aplicação via `start_app.sh`.

## Decisão

Separar os runtimes em duas imagens Docker no mesmo `pyproject.toml`:
1. **`backend` (`backend/Dockerfile`):** instala apenas dependências padrão (`uv sync --frozen --no-dev`) com `chromadb-client` (HTTP), `rank-bm25`, `sentence-transformers` e `torch` CPU.
2. **`ingest` (`backend/Dockerfile.ingest`):** instala o extra `ingest` (`uv sync --frozen --extra ingest --no-dev`) e é configurado com `profiles: ["ingest"]` no `docker-compose.yaml`, executando apenas sob demanda (`docker compose --profile ingest run --rm ingest ...`).

## Alternativas consideradas

- **Imagem única com Docling no `backend`:** descartada pelo peso da imagem e violação do requisito não funcional de manter o runtime enxuto.
- **Ingestão apenas fora do Docker:** descartada pela exigência do projeto de rodar toda a solução (incluindo bancos e execução reproduzível) em containers Docker.

## Consequências

- **Positivas:** subida rápida da aplicação web (`frontend` + `backend` + `mongodb` + `chromadb`); isolamento de falhas e dependências de parsing.
- **Negativas:** manutenção de dois Dockerfiles (`Dockerfile` e `Dockerfile.ingest`) compartilhando o mesmo `uv.lock`.
