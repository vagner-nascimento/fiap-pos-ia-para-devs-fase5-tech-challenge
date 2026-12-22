# Arquitetura — Guardiã AI (Ingestão de PDFs e RAG Multimodal)

Este documento descreve a arquitetura da camada de ingestão de protocolos oficiais, armazenamento em bancos containerizados e recuperação híbrida (RAG) da **Guardiã AI**.

---

## 1. Topologia de Containers (Docker Compose)

Todos os componentes de aplicação e persistência executam em containers via [docker-compose.yaml](../../docker-compose.yaml):

```mermaid
flowchart LR
    U[Profissional de Saúde] -->|HTTP :8080| FE[frontend\nReact 19 + Vite + Nginx]
    FE -->|/api/*| BE[backend\nFastAPI Python 3.13 enxuto :3000]
    BE -->|pymongo :27017| MDB[(mongodb\nMongoDB 7\nvol: mongodb_data)]
    BE -->|HTTP :8000| VDB[(chromadb\nChromaDB\nvol: chromadb_data)]
    BE -->|read-only| DATA[(./data)]

    ING[ingest --profile ingest\nPython 3.13 + Docling + PyMuPDF + VLM] -->|read/write| DATA
    ING -->|upsert vetores :8000| VDB
    ING -->|chunks, manifests, review :27017| MDB
```

### Serviços

| Serviço | Imagem / Dockerfile | Porta | Perfil | Papel |
|---|---|---|---|---|
| `frontend` | `frontend/Dockerfile` | `8080` | padrão | UI web React + Nginx; proxy `/api/*` → `backend` |
| `backend` | `backend/Dockerfile` (`python:3.13-slim`) | `3000` | padrão | API REST `/api/*`, `rag_service` (RRF + citações + guardrails) e BM25 em memória |
| `mongodb` | `mongo:7` | `27017` | padrão | `rag_chunks`, `rag_manifests`, `rag_review_items` e `rag_audit_logs` |
| `chromadb` | `chromadb/chroma` | `8000` | padrão | Armazenamento vetorial HNSW (embeddings `text_for_index`) |
| `ingest` | `backend/Dockerfile.ingest` (`python:3.13-slim`) | — | `ingest` | Pipeline offline sob demanda (F0–F6) para processamento dos PDFs |

---

## 2. Fluxo de Ingestão Multimodal (F0–F6)

```mermaid
flowchart TD
    PDF[3 PDFs em data/*.pdf] --> F0[F0: Diagnóstico PyMuPDF\nscripts/diagnostico_pdf.py]
    F0 --> F1[F1: Normalização de orientação\ningest/normalize.py]
    F1 --> F2[F2: Parsing Docling OCR off\ningest/parse_docling.py]
    F2 --> F2B[F2b: União de tabelas multipágina\n+ validadores ingest/tables.py]
    F2B --> F2C[F2c: Filtro de blocos\nscripts/filtro_blocos.py + filter_adapter.py]
    F2C --> F3A[F3 pré-filtro local custo $0\nLaplaciano + RapidOCR + hash + image_report]
    F3A -->|--vlm-dry-run| TRIAGE[data/review/vlm_triage_gallery.html]
    F3A --> F3[F3: VLM em imagens aprovadas\ningest/vlm.py + cache SHA-256]
    F3 --> F4[F4: Revisão manual HTML/CSV\n+ gate IN-13 ingest/review.py]
    F4 -->|rag_review_items| MDB[(MongoDB)]
    F4 --> F5[F5: Chunking tipado\ningest/chunk.py]
    F5 --> F6[F6: Indexação CPU\ningest/build_index.py]
    F6 -->|embeddings| VDB[(ChromaDB)]
    F6 -->|rag_chunks + rag_manifests| MDB
```

---

## 3. Fluxo de Recuperação Híbrida e Auditoria (F7)

```mermaid
sequenceDiagram
    participant Caller as LangGraph / UI (/api/rag/retrieve)
    participant Router as rest/routers/rag.py
    participant Svc as services/rag_service.py
    participant Chroma as chromadb (HTTP)
    participant BM25 as BM25 em memória
    participant Mongo as mongodb

    Caller->>Router: POST /api/rag/retrieve {query, k, doc_filter}
    Router->>Svc: retrieve(query, k, doc_filter)
    par Busca Híbrida
        Svc->>Chroma: query(embedding(query), n=k*3)
        Svc->>BM25: search(query, n=k*3)
    end
    Svc->>Svc: RRF (k=60) + corte CHROMA_MAX_DISTANCE=0.45 + limiar RETRIEVAL_MIN_SCORE
    Svc->>Mongo: find(rag_chunks por chunk_id)
    Svc->>Mongo: insert_one(rag_audit_logs)
    Svc-->>Router: RetrieveResult (hits + citações literais ou fallback)
    Router-->>Caller: 200 RetrieveResponse
```

### Como interpretar o campo `score` (RRF)

No modo padrão (`RERANKER_MODEL=""`), o `score` retornado por `POST /api/rag/retrieve` **não** é uma porcentagem `0–1`, mas a soma de **Reciprocal Rank Fusion (RRF)** com `k = 60` (`RRF_K`):

```text
score = 1 / (60 + rank_Chroma) + 1 / (60 + rank_BM25)
```

Cada parcela só entra na soma se o trecho aparecer na lista daquele motor (`rank` começa em `1`). Antes da fusão, o ChromaDB descarta qualquer candidato com distância cosseno acima de `CHROMA_MAX_DISTANCE=0.45`.

| Faixa de `score` | Significado |
| --- | --- |
| `0.03279` (`2/61`) | **Teto teórico** — 1º lugar simultâneo no ChromaDB e no BM25. |
| `~0.025 – 0.032` | **Consenso forte** — trecho bem ranqueado nos **dois** motores (semântico + lexical), ex.: `0.03101`. |
| `~0.017 – 0.024` | **Consenso moderado** — aparece nos dois motores, em posições mais baixas em um ou ambos. |
| `0.015 – 0.01639` (`1/61`) | **Motor único no topo** — recuperado por apenas 1 motor (teto isolado `1/61 ≈ 0.01639`; passa no corte padrão até cerca da 6ª posição). |
| `< 0.015` | **Descartado** pelo limiar padrão `RETRIEVAL_MIN_SCORE=0.015` (ou quando nenhum trecho passa em `CHROMA_MAX_DISTANCE=0.45`, acionando o fallback `"não encontrei orientação na base"`). |

> **Nota:** caso `RERANKER_MODEL` (CrossEncoder) seja habilitado, o `score` passa a refletir a pontuação do reranker e `RETRIEVAL_MIN_SCORE` precisa ser recalibrado.

---

## 4. Organização em Camadas do Backend (`backend/src/`)

- **`rest/routers/`**: endpoints FastAPI montados em `/api` (`health.py`, `rag.py`).
- **`models/rest/` e `models/database/`**: contratos Pydantic de entrada/saída HTTP e documentos MongoDB.
- **`mappers/`**: conversão entre modelos de domínio/banco e DTOs REST.
- **`services/`**: regras de negócio (`rag_service.py` com `retrieve()` e `format_citations()` consumíveis diretamente pelo nó *Consultar protocolos* do LangGraph).
- **`infra/rag/`**: configurações (`RagSettings`), cliente HTTP ChromaDB, embeddings CPU (`BAAI/bge-m3` / `multilingual-e5-base`), BM25 em memória e reranker opcional.
- **`infra/database/repositories/`**: repositórios MongoDB (`rag_chunk_repository.py`, `rag_manifest_repository.py`, `rag_review_repository.py`, `rag_audit_repository.py`).
- **`ingest/`**: pipeline modular das fases F1 a F6 + CLI `src.ingest.run`.

---

## 5. Estado do Índice Publicado e Documentos Relacionados

- **Manifesto ativo:** `idx_20261221_130939_0461953f` (**1.950 chunks**: `1.670` texto, `232` tabelas, `48` figuras/fluxogramas; `BAAI/bge-m3`).
- **Parâmetros calibrados na F8:** `RETRIEVAL_TOP_K=6`, `RETRIEVAL_MIN_SCORE=0.015`, `CHROMA_MAX_DISTANCE=0.45`.
- [Relatório de Diagnóstico e Ingestão (F0–F6)](../diagnostico.md)
- [Relatório de Avaliação do RAG (F8)](../eval_rag.md)
- [PRD — Ingestão de PDFs e RAG Multimodal](../prd/PRD_ingestao_pdf_rag.md)
- [Plano de Implementação](../prd/PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md)
- [Índice de ADRs](../adr/README.md)
