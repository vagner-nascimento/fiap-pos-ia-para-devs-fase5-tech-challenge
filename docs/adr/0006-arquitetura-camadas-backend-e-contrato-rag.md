# ADR-0006: Arquitetura em camadas no `backend/src/` e contrato REST `/api/rag/*`

- **Status:** Aceito
- **Data:** 2026-12-14

## Contexto

O PRD original propunha uma árvore `src/guardia/{ingest,rag}` isolada para interface Streamlit. Entretanto, o repositório oficial do projeto utiliza **React 19 + Vite + Nginx** no frontend e um backend FastAPI organizado em camadas (`rest/routers → services → infra/database/repositories`, `models/{rest,database}`, `mappers`, `PYTHONPATH=/app/src`) com auto-descoberta de routers em `rest/routers/__init__.py`.

## Decisão

1. Alinhar toda a implementação de ingestão e RAG às camadas existentes de `backend/src/`:
   - `backend/src/ingest/` para o pipeline offline F1–F6;
   - `backend/src/infra/rag/` e `backend/src/infra/database/repositories/` para persistência e índices;
   - `backend/src/services/rag_service.py` expondo `retrieve()` e `format_citations()` tanto para o nó "Consultar protocolos" do LangGraph quanto para a API REST;
   - `backend/src/rest/routers/rag.py` expondo `POST /api/rag/retrieve`, `GET /api/rag/manifest` e `GET /api/rag/images/{image_path:path}` sob `/api`.
2. Manter `backend/scripts/` reservado para integração dos ativos testados `diagnostico_pdf.py` e `filtro_blocos.py`.

## Alternativas consideradas

- **Pacote separado `src/guardia/`:** descartado para evitar duplicação de configuração, logging, conexão MongoDB e padrões de importação.

## Consequências

- **Positivas:** consistência total com `backend/README.md`, auto-registro de rotas no FastAPI, proxy `/api/*` do Nginx funcionando sem ajustes extras e reutilização direta pelo LangGraph.
- **Negativas:** nenhuma relevante.
