# Plano de Implementação — Ingestão de PDFs e RAG Multimodal (Guardiã AI)

**Referência:** [PRD_ingestao_pdf_rag.md](PRD_ingestao_pdf_rag.md) (v0.2) · **Data:** 14/12/2026
**Objetivo:** Guiar a implementação passo a passo do pipeline de ingestão dos 3 PDFs oficiais, persistência em bancos containerizados (`mongodb` e `chromadb`), serviço de recuperação híbrida para o LangGraph e endpoints REST `/api/rag/*` no backend FastAPI.

---

## 1. Visão Geral da Arquitetura em Containers

Toda a aplicação e seus bancos de dados executam em containers Docker orquestrados via `docker-compose.yaml` na raiz do repositório:

| Serviço | Imagem / Build | Porta Host:Container | Perfil Compose | Responsabilidade |
|---|---|---|---|---|
| `frontend` | `./frontend/Dockerfile` (React 19 + Vite + Nginx) | `8080:80` | padrão | UI web; encaminha `/api/*` para `backend:3000` |
| `backend` | `./backend/Dockerfile` (`python:3.13-slim` enxuto) | `3000:3000` | padrão | API FastAPI (`/api/*`), serviço `rag_service` (RRF + citações + guardrails), BM25 em memória, cliente HTTP ChromaDB e cliente MongoDB |
| `mongodb` | `mongo:7` | `27017:27017` | padrão | Persistência de `rag_chunks`, `rag_manifests`, `rag_review_items`, `rag_audit_logs` (volume `mongodb_data`) |
| `chromadb` | `chromadb/chroma:latest` (ou versão fixada na P0) | `8000:8000` | padrão | Banco vetorial HNSW dedicado para embeddings dos chunks (`guardia_protocolos`, volume `chromadb_data`) |
| `ingest` | `./backend/Dockerfile.ingest` (`python:3.13-slim` + CPU PyTorch + Docling + PyMuPDF) | — | `ingest` | Execução sob demanda do pipeline F0–F6; monta `./data:/app/data`, lê os 3 PDFs e popula `chromadb` + `mongodb` |

### Fluxo de comunicação entre containers

- **`backend` → `mongodb:27017`:** via `pymongo` (`infra/database/mongodb_client.py`), reutilizando `MONGO_DB_SERVER`, `MONGO_DB_USER`, `MONGO_DB_PASSWORD`, `MONGO_DB_NAME`.
- **`backend` → `chromadb:8000`:** via `chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)`.
- **`backend` ← `./data:/app/data:ro`:** volume read-only para servir imagens originais de páginas/tabelas via `GET /api/rag/images/{image_path:path}` e consultar fallback local se necessário.
- **`ingest` → `mongodb:27017` e `chromadb:8000`:** conecta na rede interna do Compose após `condition: service_healthy` de ambos os bancos.

---

## 2. Pré-requisitos Antes da Execução das Fases

1. **PDFs em `data/` (já presentes localmente, fora do git):**
   - `data/atencao_pre_natal_baixo_risco.pdf` (`MS_PRENATAL_BAIXO_RISCO_2013`)
   - `data/manual_gestacao_alto_risco.pdf` (`MS_ALTO_RISCO_2022`)
   - `data/Caderneta brasileira da gestante.pdf` (`MS_CADERNETA_GESTANTE`)
2. **Scripts existentes (já adicionados ao repositório):**
   - `backend/scripts/diagnostico_pdf.py`
   - `backend/scripts/filtro_blocos.py`
3. **Variáveis de ambiente:** configurar `.env` na raiz (e/ou `backend/.env` para execução local fora do Compose) com `GOOGLE_API_KEY` (e chaves de fallback opcionais como `GROQ_API_KEY` / `OPENAI_API_KEY`), sem versionar segredos.

---

## 3. Mapa de Arquivos a Criar ou Modificar

### Raiz e Infraestrutura Docker
- **Modificar** `docker-compose.yaml`: adicionar `chromadb`, volume `chromadb_data`, volume `./data:/app/data:ro` no `backend`, variáveis de ambiente RAG/Chroma no `backend` e serviço `ingest` (`profiles: ["ingest"]`).
- **Criar** `.gitignore` (na raiz, caso ainda não exista): ignorar `.env`, `data/*.pdf`, `data/normalized/`, `data/diagnostico/`, `data/blocks/`, `data/cache/`, `data/index/`, `.venv/`, `__pycache__/`, `.pytest_cache/`. (Decidir se `data/review/` com CSVs finais revisados ou apenas `data/review/*.html` fica ignorado — recomendar manter apenas decisões auditáveis/sintéticas ou fora do git se conter trechos grandes.)
- **Criar** `.env.example` na raiz: modelo completo das variáveis de banco, ChromaDB, VLM/LLM e RAG.
- **Modificar** `backend/Dockerfile`: atualizar base de `python:3.11-slim` para `python:3.13-slim` mantendo imagem enxuta (`uv sync --frozen --no-dev`).
- **Criar** `backend/Dockerfile.ingest`: imagem `python:3.13-slim` com dependências de sistema mínimas (`libgl1`, `libglib2.0-0` se exigido por OpenCV/Docling) e `uv sync --frozen --extra ingest --no-dev`.
- **Modificar** `backend/pyproject.toml` e regenerar `backend/uv.lock`: atualizar `requires-python = ">=3.13"`, adicionar dependências runtime do RAG (`chromadb`, `rank-bm25`, `sentence-transformers`, `langgraph`, `langchain*`, `torch` CPU), extra `ingest` (`pymupdf`, `docling`, `langchain-text-splitters`, `pandas`, `numpy`) e grupo `dev` (`pytest`, `pytest-cov`, `ruff`).
- **Atualizar** `backend/.env.example` (se existir ou criar) e `README.md` / `backend/README.md` na conclusão das fases.

### Camadas do Backend (`backend/src/`)
- `backend/src/infra/rag/config.py`: `RagSettings(BaseSettings)` centralizando envs de Chroma, embeddings, retriever e provedores LLM/VLM.
- `backend/src/infra/rag/chroma_client.py`: factory/singleton de `chromadb.HttpClient`, `get_collection()`, `test_connection()`.
- `backend/src/infra/rag/embeddings.py`: wrapper lazy/singleton para `SentenceTransformer` (`BAAI/bge-m3` ou `intfloat/multilingual-e5-base`) rodando em CPU, respeitando prefixos de query/passage quando E5.
- `backend/src/infra/rag/bm25_index.py`: tokenizador PT-BR (normalização/remoção simples de pontuação, preservação de números/doses como `150/95`, `mg`, `UI`) e índice `BM25Okapi` construído em memória a partir dos documentos de `rag_chunks` no MongoDB.
- `backend/src/infra/rag/reranker.py`: interface opcional de reranking (`CrossEncoder` ou noop configurável por env).
- `backend/src/models/database/rag.py`: modelos Pydantic para `RagChunkDocument`, `RagManifestDocument`, `RagReviewItemDocument`, `RagAuditLogDocument`.
- `backend/src/infra/database/repositories/rag_chunk_repository.py`: CRUD/upsert em lote e listagem para carga do BM25.
- `backend/src/infra/database/repositories/rag_manifest_repository.py`: gravação e consulta do manifesto ativo (`active=True`).
- `backend/src/infra/database/repositories/rag_review_repository.py`: persistência e consulta de decisões de revisão (`rag_review_items`).
- `backend/src/infra/database/repositories/rag_audit_repository.py`: gravação imutável em `rag_audit_logs`.
- `backend/src/models/rest/rag.py`: `RetrieveRequest`, `RagHitResponse`, `RetrieveResponse`, `ManifestResponse`, `HealthResponse` estendido.
- `backend/src/mappers/rag_mapper.py`: conversão entre `RagChunkDocument` / resultados de busca e `RagHitResponse` / `Hit`.
- `backend/src/services/rag_service.py`:
  - `retrieve(query: str, k: int | None = None, doc_filter: str | None = None, min_score: float | None = None) -> RetrieveResult` (compatível com o nó "Consultar protocolos" do LangGraph).
  - `format_citations(hits: list[Hit]) -> str` (formato literal `"o protocolo X, p. Y, indica..."` + aviso de VLM revisado).
  - Reciprocal Rank Fusion (RRF), aplicação de limiar e fallback `"não encontrei orientação na base"`, e gravação assíncrona/síncrona em `rag_audit_logs`.
- `backend/src/rest/routers/rag.py`: rotas `/rag/retrieve`, `/rag/manifest`, `/rag/images/{image_path:path}` (auto-registradas sob `/api` por `rest/routers/__init__.py`).
- `backend/src/rest/routers/health.py` e `backend/src/models/rest/health.py`: incluir verificação de `chromadb` além de `mongodb`.
- `backend/src/server.py`: atualizar `lifespan` para verificar `mongodb` + `chromadb` (logando warning se coleção ainda vazia antes da ingestão, sem travar subida antes da F6) e carregar o índice BM25 em memória se já houver chunks.

### Pipeline de Ingestão (`backend/src/ingest/`) e Apoio
- `backend/src/ingest/catalog.py`: registro dos 3 PDFs (`doc_id`, arquivo, título, instituição, ano, versão).
- `backend/src/ingest/normalize.py` (F1)
- `backend/src/ingest/parse_docling.py` (F2)
- `backend/src/ingest/tables.py` (F2b)
- `backend/src/ingest/filter_adapter.py` (F2c — wrapper que chama `backend/scripts/filtro_blocos.py` preservando contrato)
- `backend/src/ingest/vlm.py` (F3)
- `backend/src/ingest/review.py` (F4)
- `backend/src/ingest/chunk.py` (F5)
- `backend/src/ingest/build_index.py` (F6)
- `backend/src/ingest/run.py` (orquestrador CLI retomável)
- `backend/prompts/vlm_classify_v1.md`, `backend/prompts/vlm_table_v1.md`, `backend/prompts/vlm_flowchart_v1.md`
- `backend/eval/questions.yaml`, `backend/eval/run_eval.py`

### Documentação de Arquitetura e ADRs (`docs/`)
- `docs/architecture/README.md`: visão geral da arquitetura da solução (topologia de containers Docker `frontend`, `backend`, `mongodb`, `chromadb`, `ingest`; diagramas Mermaid dos fluxos de ingestão e consulta RAG; organização em camadas de `backend/src/`; collections MongoDB e ChromaDB; integração com LangGraph e endpoints `/api/rag/*`).
- `docs/adr/README.md`: índice cronológico dos Architecture Decision Records (ADRs) e template padrão (*Contexto, Decisão, Alternativas consideradas, Consequências, Status*).
- ADRs iniciais cobrindo as decisões estruturais do projeto:
  - `docs/adr/0001-bancos-containerizados-chromadb-e-mongodb.md`
  - `docs/adr/0002-separacao-backend-enxuto-e-servico-ingest-profile.md`
  - `docs/adr/0003-python-3-13-e-dependencias-uv-cpu.md`
  - `docs/adr/0004-pipeline-multimodal-docling-pymupdf-vlm-e-gate-revisao.md`
  - `docs/adr/0005-recuperacao-hibrida-rrf-e-indexacao-parent-child.md`
  - `docs/adr/0006-arquitetura-camadas-backend-e-contrato-rag.md`

> **Regra de manutenção contínua:** qualquer mudança relevante de arquitetura, contrato de dados, provedor ou estratégia tomada durante a execução das fases deve gerar um novo ADR (ou atualizar o status de um existente para `Superseded`) e refletir-se em `docs/architecture/README.md`.

---

## 4. Plano Detalhado por Fase

### Fase P0 — Infraestrutura Docker, Python 3.13 e Dependências
**Pré-requisitos:** repositório limpo; scripts `diagnostico_pdf.py` e `filtro_blocos.py` posicionados (ou prontos para posicionar) em `backend/scripts/`.

**Implementação:**
1. Atualizar `backend/pyproject.toml` para `requires-python = ">=3.13"`, configurar fonte PyTorch CPU em `[tool.uv.sources]` / `[[tool.uv.index]]` (`https://download.pytorch.org/whl/cpu`) e organizar dependências em:
   - `dependencies`: stack FastAPI atual + `chromadb`, `rank-bm25`, `sentence-transformers`, `langgraph`, `langchain*`, `torch` (CPU).
   - `[project.optional-dependencies].ingest`: `pymupdf`, `docling`, `langchain-text-splitters`, `pandas`, `numpy`.
   - `[project.optional-dependencies].dev`: `pytest`, `pytest-cov`, `ruff`.
2. Rodar `cd backend && uv lock` e validar que a resolução de `torch` traz apenas wheels CPU (sem CUDA).
3. Atualizar `backend/Dockerfile` para `FROM python:3.13-slim` mantendo `uv sync --frozen --no-dev`.
4. Criar `backend/Dockerfile.ingest` com `FROM python:3.13-slim` e `uv sync --frozen --extra ingest --no-dev`.
5. Atualizar `docker-compose.yaml`:
   - Adicionar serviço `chromadb` (`chromadb/chroma`, porta `8000:8000`, volume `chromadb_data:/chroma/chroma`, healthcheck HTTP em `/api/v2/heartbeat` ou `/api/v1/heartbeat` conforme versão fixada).
   - Atualizar `backend` com `depends_on` em `mongodb` e `chromadb`, montar `./data:/app/data:ro` e injetar `CHROMA_HOST`, `CHROMA_PORT`, `CHROMA_COLLECTION`, `RAG_DATA_DIR`, `RAG_IMAGES_DIR`, `EMBEDDING_MODEL`.
   - Adicionar serviço `ingest` com `profiles: ["ingest"]`, build `backend/Dockerfile.ingest`, volume `./data:/app/data`, `depends_on` em `mongodb` e `chromadb`.
6. Criar `.gitignore` e `.env.example` na raiz.
7. Estender `backend/src/infra/rag/config.py`, `chroma_client.py` e `health.py` para checar `mongodb` + `chromadb`.
8. Criar a estrutura base de documentação técnica em `docs/`:
   - `docs/architecture/README.md` (visão inicial da topologia de containers e camadas do backend).
   - `docs/adr/README.md` (índice e template) e os ADRs fundacionais (`0001`, `0002`, `0003` e `0006`).

**Critérios de aceite:**
- `docker compose config` valida sem erros.
- `docker compose up -d --build` sobe `frontend`, `backend`, `mongodb` e `chromadb` saudáveis.
- `curl -s http://localhost:3000/api/health` retorna `status: "healthy"` com `database` (MongoDB) e `vector_store` (ChromaDB) saudáveis.
- `docker compose --profile ingest build ingest` constrói a imagem de ingestão sem baixar pacotes CUDA.
- `cd backend && uv run --extra dev pytest` passa.
- `docs/architecture/README.md` e `docs/adr/0001..0003,0006` criados e referenciados no índice `docs/adr/README.md`.

---

### Fase F0 — Diagnóstico Completo dos 3 PDFs
**Pré-requisitos:** Fase P0 concluída; `backend/scripts/diagnostico_pdf.py` presente no repositório.

**Implementação:**
1. Executar `diagnostico_pdf.py` dentro do container `ingest` nos 3 PDFs em `data/`, gerando `data/diagnostico/{baixo_risco,alto_risco,caderneta}/`:
   ```sh
   docker compose --profile ingest run --rm ingest \
     uv run --no-sync python scripts/diagnostico_pdf.py \
     /app/data/atencao_pre_natal_baixo_risco.pdf \
     /app/data/manual_gestacao_alto_risco.pdf \
     "/app/data/Caderneta brasileira da gestante.pdf" \
     --out /app/data/diagnostico --extract-images --previews --normalize
   ```
2. Caso algum PDF retorne `0` tabelas nativas inesperadamente, investigar páginas conhecidas usando `--probe <indices>` com o **índice base 1 do PDF**.
3. Consolidar os números (total de páginas, `TABELAS_NATIVAS_n`, `TABELAS_PROVAVEIS_TEXTO_n`, `FIGURAS_CANDIDATAS_n`, páginas com rotação/`ORIENTACAO_MISTA`, páginas escaneadas, tabelas multipágina candidatas e edição/ano real da *Caderneta Brasileira da Gestante*) em `docs/diagnostico.md`.

**Critérios de aceite:**
- `page_report.csv`, `image_report.csv`, `report.json` e `tabelas_multipagina.json` gerados para os 3 PDFs.
- `docs/diagnostico.md` documentando as contagens por documento e listando páginas `needs_review`.

---

### Fase F1 — Normalização de Orientação
**Pré-requisitos:** Fase F0 concluída.

**Implementação:**
1. Criar `backend/src/ingest/catalog.py` mapeando os 3 PDFs (`doc_id`, caminho em `data/`, título, instituição, ano, versão).
2. Criar `backend/src/ingest/normalize.py`:
   - Lê os resultados do diagnóstico (`report.json` / cálculo de `ângulo_do_texto − page.rotation`).
   - Aplica `page.set_rotation(ângulo_do_texto % 360)` apenas quando a página tem orientação uniforme rotacionada; **não** gira páginas com `ORIENTACAO_MISTA` ou `TEXTO_INCLINADO` (registra em `needs_manual_review`).
   - Salva `<doc_id>_normalizado.pdf` em `data/normalized/` e `data/normalized/rotation_map.json` (mapeando `doc_id` + `page` → `rotation_applied`, `apparent_orientation_before`, `apparent_orientation_after`, `page_label`, `flags`).
   - Extrai o rótulo impresso da página (`page.get_label()` com fallback para cabeçalho/rodapé numérico se o PDF não tiver `/PageLabels`).

**Testes automatizados (sem rede):**
- `backend/tests/ingest/test_normalize.py`: usando PDF sintético PyMuPDF com página normal (0°), página com texto deitado (90°/270°) e página com `ORIENTACAO_MISTA` → validar `apparent_orientation == 0` após normalização e preservação da página mista sem rotação.

**Critérios de aceite:**
- Testes de orientação passam em `pytest`.
- Os 3 PDFs normalizados e `rotation_map.json` gerados em `data/normalized/`.

---

### Fase F2, F2b e F2c — Parsing com Docling, União Multipágina e Filtro de Blocos
**Pré-requisitos:** Fase F1 concluída; `backend/scripts/filtro_blocos.py` presente em `backend/scripts/`.

**Implementação:**
1. **F2 (`backend/src/ingest/parse_docling.py`):**
   - Executa Docling sobre `<doc_id>_normalizado.pdf` com **OCR desligado** por padrão.
   - Converte cada elemento para o contrato `blocks.jsonl` (Seção 7.1 do PRD): `doc`, `block_id`, `page` (base 1), `page_label`, `type`, `level`, `text`, `table_markdown`, `bbox`, `section_path`, `image_path`, `extraction_method="native"`, `rotation_applied`, `flags`.
   - Exporta tabelas nativas como Markdown preservando legenda superior, `section_path` e notas/fonte imediatamente adjacentes.
   - Faz checagem cruzada com `page_report.csv` (PyMuPDF): se PyMuPDF indicou `TABELAS_NATIVAS_n` e Docling não detectou tabela na página, emite alerta para revisão.
2. **F2b (`backend/src/ingest/tables.py`):**
   - Implementa união de tabelas multipágina combinando `tabelas_multipagina.json` (F0) + cabeçalho normalizado igual entre o fim da página *p* e o topo da página *p+1* (ou marcadores "continua"/"continuação").
   - Remove o cabeçalho repetido na página seguinte, concatena linhas, atualiza `page_start`/`page_end` e `page_labels`.
   - **Proteção contra falso positivo:** tabelas separadas por título/parágrafo clínico substancial ou mudança de `section_path` **não** devem ser unidas mesmo que possuam cabeçalhos semelhantes.
   - Implementa validadores de integridade: consistência do número de colunas por linha e checagem de continuidade numérica quando a 1ª coluna é sequência inteira (ex.: semanas gestacionais 6→42).
3. **F2c (`backend/src/ingest/filter_adapter.py`):**
   - Invoca `backend/scripts/filtro_blocos.py` via `--out <dir_temporario>`, lê `blocks_kept.jsonl` e `blocks_dropped.jsonl`, reanexa os campos completos de `BlockRecord` e aplica `keep_cross_page_duplicates` para restaurar citações repetidas em páginas diferentes sem modificar o script original.

**Testes automatizados (sem rede):**
- `backend/tests/ingest/test_tables.py`:
  - Fixture sintética simulando a Tabela 1 de IMC em 2 páginas (28×5 + 11×5 com cabeçalho repetido e marcadores) → resulta em 1 tabela de 37 linhas com sequência 6→42 contígua.
  - Caso de regressão: duas tabelas distintas em páginas consecutivas com mesmo cabeçalho mas separadas por subtítulo/texto → **não** são unidas.
  - Validador detectando linha faltante e número divergente de colunas.
- `backend/tests/ingest/test_filter.py`: capa/ficha, sumário, referências descartadas, próximo capítulo mantido, e `table`/`figure`/`caption` nunca descartados por tamanho.

**Critérios de aceite:**
- `blocks_kept.jsonl` e `blocks_dropped.jsonl` gerados para os 3 PDFs.
- Tabela 1 (IMC) do *Pré-Natal de Baixo Risco* consolidada como 1 tabela de 37 linhas (semanas 6–42 contíguas).
- Inspeção de amostra de `blocks_dropped.jsonl` confirmando ausência de conteúdo clínico perdido.

---

### Fase F3 — Pipeline VLM nas Imagens (Classificação e Transcrição)
**Pré-requisitos:** Fase F2c concluída; `GOOGLE_API_KEY` configurada no `.env` apenas para execução real da ingestão (testes rodam 100% mockados).

**Implementação:**
1. Criar prompts versionados em `backend/prompts/`:
   - `vlm_classify_v1.md`: classifica imagem em `fluxograma | tabela | decorativa | outra` e informa `orientation_deg` (`0 | 90 | 180 | 270`), retornando JSON estrito validado por Pydantic.
   - `vlm_table_v1.md`: transcreve tabela-imagem para Markdown fiel (sem interpretar, arredondar ou completar células).
   - `vlm_flowchart_v1.md`: converte fluxograma em `flow_mermaid` + `flow_steps` (lista `"se X → então Y"`) + `description`.
2. Criar `backend/src/ingest/vlm.py`:
   - **Pré-filtro local custo zero (`ImagePrefilterConfig` / `prefilter_figure_blocks`):** descarta antes da API imagens com `kind` decorativo/texto sobreposto em `image_report.csv`, hashes repetidos (>2x), tiras finas (`min_side_px=120`, `max_aspect_ratio=5.0`), borrões (`min_laplacian_var=50.0`) e imagens sem texto via RapidOCR (`min_ocr_chars=15`, desabilitável via `--no-vlm-ocr-filter`). Suporta `--vlm-dry-run` (e CLI avulsa `python -m src.ingest.vlm --triage-dir ...`) gerando `data/review/vlm_triage_report.json` e `data/review/vlm_triage_gallery.html` com caminhos relativos.
   - **Chamada 1:** classifica + detecta rotação nas imagens aprovadas pelo pré-filtro. Se `decorativa`, descarta para auditoria. Se `orientation_deg != 0`, rotaciona o recorte de imagem antes da Chamada 2 e salva o recorte girado em `data/diagnostico/...` para exibição correta na UI.
   - **Chamada 2:** executa transcrição/conversão com `temperature=0`.
   - **Cache determinístico** em `data/cache/vlm/` indexado por SHA-256 `(bytes_imagem + versao_prompt + provider + model)`.
   - **Resiliência:** rate limiter respeitando `VLM_MAX_RPM` + backoff exponencial + failover configurável (`LLM_FALLBACK_PROVIDERS`).
   - Emite `blocks_vlm.jsonl` com `extraction_method="vlm"`, `reviewed=False`.

**Testes automatizados (sem rede):**
- `backend/tests/ingest/test_vlm.py`: mock do cliente LLM/VLM e OCR validando:
  - Pré-filtro local rejeita tiras, borrões, logos repetidos, texto sobreposto e imagens sem texto, mantendo zero chamadas VLM em `dry_run=True` e gerando galeria HTML/JSON.
  - Cache hit evita segunda chamada ao provedor para mesma imagem+prompt+modelo.
  - Validação estrita de schema JSON na Chamada 1.
  - Rotação aplicada ao recorte quando `orientation_deg == 90`.
  - Failover acionado quando o provedor principal lança erro transitório.

**Critérios de aceite:**
- Testes de cache, schema, rotação e failover passam sem rede.
- Amostra real das imagens dos 3 PDFs processada e gravada em `blocks_vlm.jsonl`.

---

### Fase F4 — Revisão Manual e Gate IN-13
**Pré-requisitos:** Fase F3 concluída.

**Implementação:**
1. Criar `backend/src/models/database/rag.py` (`RagReviewItemDocument`) e `backend/src/infra/database/repositories/rag_review_repository.py`.
2. Criar `backend/src/ingest/review.py` com dois subcomandos/etapas:
   - **`export` (geração do pacote de revisão):**
     - Seleciona todos os blocos com `extraction_method == "vlm"` **e** todas as tabelas nativas detectadas pela **heurística de dosagem** (regex com limites de palavra, case-insensitive, para `mg`, `g/h`, `mL`, `UI`, `dose`, `mcg`).
     - Quando houver texto nativo na mesma `bbox`/página de um bloco `vlm`, compara tokens/números e inclui flag `divergence_alert=True` se houver divergência (IN-14).
     - Gera `data/review/review_package.html` (visualização lado a lado: imagem original já girada × Markdown/Mermaid transcrito × alertas) e `data/review/review_decisions.csv` (colunas: `block_id`, `doc`, `page`, `page_label`, `type`, `extraction_method`, `is_dosage`, `divergence_alert`, `status` [`pending|approved|corrected|rejected`], `reviewed_by`, `corrected_content`, `notes`).
   - **`apply` (aplicação e persistência no MongoDB):**
     - Lê `data/review/review_decisions.csv` preenchido pelos revisores.
     - Atualiza os documentos na collection `rag_review_items` do MongoDB com timestamp e `reviewed_by`.
     - Produz `data/blocks/blocks_reviewed.jsonl`:
       - Blocos aprovados/corrigidos recebem `reviewed=True`, `reviewed_by=<nome>` e conteúdo atualizado.
       - Tabelas nativas **sem** dosagem recebem `reviewed="auto"`.
       - Qualquer bloco `vlm` ou tabela de dosagem com `status != approved/corrected` permanece `reviewed=False` e é **barrado pelo gate IN-13**.
3. Registrar `docs/adr/0004-pipeline-multimodal-docling-pymupdf-vlm-e-gate-revisao.md` (atualizando o índice em `docs/adr/README.md`).

**Testes automatizados (sem rede):**
- `backend/tests/ingest/test_review_gate.py`:
  - Verifica heurística de dosagem (`mg`, `g/h`, `mL`, `UI`, `dose`, `mcg`) e ausência de falsos positivos triviais.
  - Garante que bloco `vlm` sem `reviewed=True` **não** passa para `chunks.jsonl`/índice.
  - Garante que tabela nativa de dosagem sem `reviewed=True` **não** passa.
  - Garante que tabela nativa sem dosagem passa com `reviewed="auto"`.

**Critérios de aceite:**
- Pacote HTML/CSV gerado em `data/review/`.
- 100% das tabelas de dosagem e blocos `vlm` revisados manualmente e persistidos em `rag_review_items` no MongoDB com `reviewed=True` antes da Fase F5/F6.
- ADR `0004` publicado e indexado em `docs/adr/README.md`.

---

### Fase F5 — Chunking Tipado e Enriquecimento de Metadados
**Pré-requisitos:** Fase F4 concluída.

**Implementação:**
1. Criar `backend/src/ingest/chunk.py`:
   - Consome `blocks_reviewed.jsonl` aplicando o **gate IN-13** na entrada (descarta/loga qualquer item `vlm` ou dosagem com `reviewed != True`).
   - **Tabela (`type == "table"`):** mantém 1 chunk inteiro sempre que possível; se exceder o limite configurado (ex.: > 1500 tokens), fatia por grupos de linhas **repetindo o cabeçalho Markdown** em cada parte. `text_for_index` = título do documento + `section_path` + legenda + cabeçalhos das colunas + frases introdutórias adjacentes; `content` = tabela completa em Markdown + nota de fonte.
   - **Fluxograma (`type == "figure"` classificada como fluxograma):** nunca dividido. `text_for_index` = `section_path` + legenda + `description` + termos dos `flow_steps`; `content` = `flow_mermaid` + lista `"se → então"` + `description`.
   - **Texto corrido (`text`, `list_item`, `title`):** agrupa por `section_path` em janelas de **500–800 tokens** com **sobreposição de 80–120 tokens**, nunca quebrando no meio de uma lista/critério. Aqui `text_for_index == content` (com prefixo contextual `[Documento | Seção]`).
   - Preserva `page_start`, `page_end`, `page_labels`, `image_paths` (relativos a `RAG_IMAGES_DIR`), `extraction_method`, `reviewed`, `reviewed_by`, `rotation_applied`, `row_count`.
   - Emite `data/index/chunks.jsonl`.

**Testes automatizados (sem rede):**
- `backend/tests/ingest/test_chunk.py`:
  - Verifica que tabelas e fluxogramas não são cortados no meio e têm `text_for_index != content`.
  - Verifica fatiamento de tabela gigante com repetição de cabeçalho.
  - Verifica respeito à faixa de tokens e preservação de listas em texto corrido.

**Critérios de aceite:**
- `data/index/chunks.jsonl` gerado para os 3 PDFs com 0 violações do gate IN-13.

---

### Fase F6 — Construção do Índice nos Bancos Containerizados (ChromaDB + MongoDB)
**Pré-requisitos:** Fase F5 concluída; containers `mongodb` e `chromadb` saudáveis.

**Implementação:**
1. Criar `backend/src/infra/rag/embeddings.py` carregando `BAAI/bge-m3` (ou `intfloat/multilingual-e5-base` se configurado em `EMBEDDING_MODEL`) em CPU com semente fixa.
2. Criar repositórios MongoDB:
   - `backend/src/infra/database/repositories/rag_chunk_repository.py` (collection `rag_chunks`, índice único em `chunk_id`).
   - `backend/src/infra/database/repositories/rag_manifest_repository.py` (collection `rag_manifests`, marca versão anterior como `active=False` e nova como `active=True`).
3. Criar `backend/src/ingest/build_index.py`:
   - Lê `data/index/chunks.jsonl`, calcula hash SHA-256 dos chunks e dos 3 PDFs originais.
   - Gera embeddings a partir de `text_for_index` e faz upsert em lote na collection `CHROMA_COLLECTION` do container `chromadb` (`CHROMA_HOST:CHROMA_PORT`), armazenando metadados filtráveis (`doc`, `type`, `page_start`, `page_end`, `extraction_method`, `reviewed`, `manifest_id`).
   - Faz upsert idempotente de todos os chunks em `rag_chunks` no MongoDB.
   - Grava o novo manifesto em `rag_manifests` (MongoDB) e salva cópia em `data/index/manifest.json`.
4. Criar `backend/src/ingest/run.py` permitindo re-executar de forma retomável a ingestão completa ou estágios específicos via:
   ```sh
   docker compose --profile ingest run --rm ingest uv run --no-sync python -m src.ingest.run --from f0 --to f6
   ```

**Testes automatizados (sem rede):**
- `backend/tests/ingest/test_build_index.py`: com mocks de ChromaDB e MongoDB, valida geração de `manifest.json`, contagem por tipo, hashes e idempotência de upsert.

**Critérios de aceite:**
- `rag_chunks` e `rag_manifests` populados no `mongodb`.
- Vetores populados na collection `guardia_protocolos` no container `chromadb`.
- Comando único `docker compose --profile ingest run --rm ingest ...` reproduz o índice de ponta a ponta.

---

### Fase F7 — Retriever Híbrido, Auditoria, Integração LangGraph e Endpoints REST
**Pré-requisitos:** Fase F6 concluída.

**Implementação:**
1. Criar `backend/src/infra/rag/bm25_index.py`:
   - Constrói `BM25Okapi` em memória a partir de `text_for_index` dos chunks carregados de `rag_chunks` (MongoDB) no startup do `backend`.
   - Tokenização preserva termos clínicos e valores numéricos (ex.: `150/95`, `mg`, `UI`, `pré-eclâmpsia`).
2. Criar `backend/src/infra/rag/reranker.py`: suporte opcional a reranker (`RERANKER_MODEL` se definido, senão bypass limpo).
3. Criar `backend/src/infra/database/repositories/rag_audit_repository.py`: insere documentos imutáveis em `rag_audit_logs`.
4. Criar `backend/src/services/rag_service.py`:
   - **`retrieve(query: str, k: int | None = None, doc_filter: str | None = None, min_score: float | None = None) -> RetrieveResult`:**
     - Executa busca densa no `chromadb` (top `k * 3`) e busca lexical no `BM25` em memória (top `k * 3`) em paralelo/sequência rápida.
     - Combina rankings via **Reciprocal Rank Fusion (RRF)**: `score = sum(1 / (60 + rank_i))`.
     - Aplica reranker opcional e filtra por `RETRIEVAL_MIN_SCORE`.
     - Busca os documentos completos (`content`, `image_paths`, `page_labels`, `extraction_method`, `reviewed`, `reviewed_by`, `version`) em `rag_chunks` (MongoDB) preservando a ordem do ranking.
     - Se nenhum chunk atingir o limiar → `found=False`, `fallback_message="não encontrei orientação na base"`.
     - Registra evento em `rag_audit_logs` com `trace_id`, `query`, `hits`, `manifest_id` e `fallback_triggered`.
   - **`format_citations(hits: list[Hit]) -> str`:**
     - Formata trechos no padrão literal `"o protocolo <título>, p. <page_labels>, indica..."` e adiciona aviso `"transcrito automaticamente e revisado por <reviewed_by>"` quando `extraction_method == "vlm"`.
5. Criar `backend/src/models/rest/rag.py`, `backend/src/mappers/rag_mapper.py` e `backend/src/rest/routers/rag.py`:
   - `POST /api/rag/retrieve`
   - `GET /api/rag/manifest`
   - `GET /api/rag/images/{image_path:path}` (com validação estrita contra *path traversal* resolvendo caminho real dentro de `RAG_IMAGES_DIR`).
6. Atualizar `backend/src/server.py` para inicializar cliente ChromaDB e carregar índice BM25 no `lifespan`.
7. Registrar `docs/adr/0005-recuperacao-hibrida-rrf-e-indexacao-parent-child.md` e atualizar `docs/architecture/README.md` com o fluxo completo de consulta RAG e contrato `/api/rag/*`.

**Testes automatizados (sem rede):**
- `backend/tests/services/test_rag_service.py`: testes de RRF, fallback quando abaixo do limiar, formatação de citações com aviso VLM, filtro por `doc`, gravação de auditoria.
- `backend/tests/rest/test_rag_router.py`: `TestClient(create_app())` com mocks de repositórios e ChromaDB testando `/api/rag/retrieve`, `/api/rag/manifest`, `/api/rag/images/...` (incluindo rejeição 400/403/404 para `../../etc/passwd`) e `/api/health`.

**Critérios de aceite:**
- Todos os testes unitários e de API passam com `pytest`.
- `docker compose up -d --build` sobe a stack completa e `curl -X POST http://localhost:3000/api/rag/retrieve` retorna hits reais com citações, imagens acessíveis via `/api/rag/images/...` e log gravado em `rag_audit_logs`.
- ADR `0005` publicado e `docs/architecture/README.md` atualizado.

---

### Fase F8 — Avaliação de Recuperação e Calibração
**Pré-requisitos:** Fase F7 concluída e stack rodando com índice carregado.

**Implementação:**
1. Criar `backend/eval/questions.yaml` com **15–20 perguntas** cobrindo os **3 PDFs** e todas as categorias exigidas na Seção 11.2 do PRD:
   - Texto corrido (*Alto Risco*, *Baixo Risco* e *Caderneta da Gestante*).
   - Tabela nativa (incluindo Tabela 1 de IMC em semanas 6–32 e semanas 33–42).
   - Tabela transcrita de imagem (VLM).
   - Fluxograma (decisão que existe só na imagem).
   - Tabela de dosagem (ex.: sulfato de magnésio, anti-hipertensivos).
   - 3–4 perguntas **sem resposta** na base (esperado: `found == False`).
   - Termos exatos + sinônimos.
2. Criar `backend/eval/run_eval.py` executando 3 modos comparativos (`vector_only`, `bm25_only`, `hybrid_rrf`) contra o `backend`/serviço com o índice real, calculando:
   - `Recall@1`, `Recall@3`, `Recall@5` global e por categoria.
   - Taxa de rejeição correta nas perguntas sem resposta (100% esperada).
   - Latência p50/p95 por consulta em CPU.
3. Calibrar `RETRIEVAL_MIN_SCORE` com base na distribuição de scores das perguntas respondíveis vs. sem resposta, atualizar `.env.example` / `docker-compose.yaml` e gerar relatório em `docs/eval_rag.md`.
4. Consolidar `docs/architecture/README.md` (diagramas finais, parâmetros calibrados e links para `docs/diagnostico.md`, `docs/eval_rag.md` e `docs/adr/README.md`) e revisar o status de todos os ADRs em `docs/adr/`.

**Critérios de aceite:**
- `docs/eval_rag.md` gerado com métricas reais medidas (sem estimativas), comparação vetorial × BM25 × híbrido e justificativa do `RETRIEVAL_MIN_SCORE` escolhido.
- Perguntas sem resposta retornam `"não encontrei orientação na base"` em 100% dos casos do conjunto de teste.
- `docs/architecture/README.md` e `docs/adr/` atualizados e consistentes com a implementação entregue.

---

## 5. Checklist de Qualidade e Comandos de Verificação

### Verificação de qualidade de código e testes (local ou container)
```sh
cd backend
uv run --extra dev ruff check src tests
uv run --extra dev pytest --cov=src --cov-report=term-missing
```

### Operação padrão da stack em Docker
```sh
# Subir aplicação + MongoDB + ChromaDB
docker compose -f docker-compose.yaml up -d --build

# Rodar ingestão completa (sob demanda, com profile ingest)
docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
  uv run --no-sync python -m src.ingest.run --from f0 --to f6

# Verificar saúde (API + MongoDB + ChromaDB)
curl -s http://localhost:3000/api/health
```
