# ADR-0001: Bancos containerizados — ChromaDB dedicado e MongoDB 7

- **Status:** Aceito
- **Data:** 2026-12-14

## Contexto

O projeto já executa em Docker Compose com um banco MongoDB 7 (`mongodb`). O PRD inicial previa Chroma embarcado em pasta local (`data/index/`), o que acoplaria o armazenamento vetorial ao filesystem de um único container e dificultaria o acesso simultâneo entre o serviço de ingestão e o backend da API.

## Decisão

Adotar dois bancos containerizados e persistidos por volumes nomeados no `docker-compose.yaml`:
1. **`chromadb`** (`chromadb/chroma`, porta `8000`, volume `chromadb_data`): armazena exclusivamente os vetores e metadados filtráveis de busca semântica (`guardia_protocolos`), acessado via `chromadb.HttpClient`.
2. **`mongodb`** (`mongo:7`, porta `27017`, volume `mongodb_data`): armazena os chunks completos (`rag_chunks`), manifestos de versão (`rag_manifests`), decisões de revisão humana (`rag_review_items`) e logs imutáveis de auditoria (`rag_audit_logs`).
3. **BM25:** carregado em memória pelo `backend` a partir de `rag_chunks` no MongoDB, evitando artefatos pickle acoplados a disco.

## Alternativas consideradas

- **Chroma embarcado em disco:** descartado por dificultar isolamento entre `ingest` e `backend` em containers distintos.
- **PostgreSQL + pgvector:** descartado para aproveitar o MongoDB 7 já configurado no repositório.
- **Qdrant:** descartado por simplicidade de aderência ao ecossistema LangChain/Chroma já previsto no PRD.

## Consequências

- **Positivas:** stack 100% containerizada; separação clara entre vetores (Chroma) e metadados/auditoria/revisão (MongoDB); fácil reconstrução do índice pelo serviço `ingest`.
- **Negativas:** exige healthcheck e coordenação de startup de mais um serviço (`chromadb`) no Docker Compose.
