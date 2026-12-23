# Backend — Guardiã AI (FIAP POS IA)

API REST em **Python 3.13** usando FastAPI, Uvicorn e `uv`, responsável pela camada de recuperação híbrida (RAG) e auditoria, além do módulo offline/containerizado de ingestão multimodal de PDFs (`src.ingest`).

## Estrutura e pacotes

```text
backend/
├── Dockerfile                         # imagem enxuta de runtime (Python 3.13-slim, sem Docling/PyMuPDF)
├── Dockerfile.ingest                  # imagem do serviço `ingest` (Python 3.13-slim + Docling + PyMuPDF + CPU)
├── pyproject.toml                     # dependências padrão, extras [ingest] e [dev], índice pytorch-cpu
├── uv.lock                            # lockfile reproduzível
├── .python-version                    # fixa Python 3.13 para o `uv`
├── scripts/
│   ├── diagnostico_pdf.py             # diagnóstico prévio PyMuPDF por página/imagem/tabela
│   └── filtro_blocos.py               # filtro estrutural de blocos (`blocks_kept` / `blocks_dropped`)
├── prompts/                           # prompts versionados do VLM (vlm_classify_v1, vlm_table_v1, vlm_flowchart_v1)
├── eval/
│   ├── questions.yaml                 # conjunto de avaliação Recall@k e perguntas sem resposta
│   └── run_eval.py                    # comparativo vector_only × bm25_only × hybrid_rrf
├── tests/                             # suíte pytest 100% offline (unitários + integração com mocks)
└── src/
    ├── infra/
    │   ├── azure/                     # ponto reservado para integrações Azure
    │   ├── database/
    │   │   ├── mongodb_client.py      # cliente, conexão e acesso a collections MongoDB
    │   │   └── repositories/          # rag_chunk, rag_manifest, rag_review e rag_audit
    │   └── rag/                       # config (RagSettings), chroma_client, bm25_index, embeddings, reranker
    ├── ingest/                        # pipeline F1–F6 (catalog, normalize, parse_docling, tables, filter_adapter, mermaid, vlm, review, chunk, build_index, run)
    ├── mappers/rag_mapper.py          # conversões entre documentos MongoDB, domínio e REST
    ├── models/
    │   ├── database/rag.py            # modelos das collections rag_chunks, rag_manifests, rag_review_items, rag_audit_logs
    │   └── rest/{health,rag}.py       # contratos HTTP Pydantic v2
    ├── observability/logger.py        # configuração de logging
    ├── rest/routers/
    │   ├── __init__.py                # descoberta e registro automático de rotas sob /api
    │   ├── health.py                  # GET /api/health (MongoDB + ChromaDB)
    │   └── rag.py                     # POST /api/rag/retrieve, GET /api/rag/manifest, GET /api/rag/images/{image_path}
    ├── services/rag_service.py        # retrieve(), format_citations(), RRF, guardrails e auditoria
    ├── main.py                        # carrega .env e inicia Uvicorn na porta 3000
    └── server.py                      # cria FastAPI, valida MongoDB/ChromaDB e pré-carrega BM25 no lifespan
```

`server.py` cria a aplicação FastAPI e monta os routers sob `/api`. No startup (`lifespan`), verifica o MongoDB (obrigatório), testa o ChromaDB e carrega o índice BM25 em memória a partir de `rag_chunks`.

## Rotas atuais

| Método | Caminho | Descrição |
| --- | --- | --- |
| `GET` | `/api/health` | Retorna `status` (`healthy`/`degraded`), `timestamp`, `database` (MongoDB) e `vector_store` (ChromaDB). |
| `POST` | `/api/rag/retrieve` | Recebe `{query, k?, doc_filter?, min_score?}`, executa busca híbrida RRF, aplica limiar e grava `rag_audit_logs`. |
| `GET` | `/api/rag/manifest` | Retorna o manifesto ativo (`rag_manifests`) com documentos, hashes e contagens (`404` antes da ingestão). |
| `GET` | `/api/rag/images/{image_path}` | Serve imagens extraídas dentro de `RAG_IMAGES_DIR` com proteção contra *path traversal*. |

A documentação OpenAPI fica disponível em `/docs` e `/openapi.json` (`http://localhost:3000/docs`).

### Interpretação do campo `score` em `/api/rag/retrieve`

No modo padrão (`RERANKER_MODEL=""`), o campo `score` **não** é uma porcentagem `0–1`: é a pontuação **RRF (Reciprocal Rank Fusion)** com `k = 60` (`RRF_K`):

`score = 1 / (60 + rank_Chroma) + 1 / (60 + rank_BM25)`

O ChromaDB aplica antes da fusão o corte semântico `CHROMA_MAX_DISTANCE=0.45`; em seguida, o serviço aplica `RETRIEVAL_MIN_SCORE=0.015`.

| Faixa de `score` | Interpretação |
| --- | --- |
| `0.03279` (`2/61`) | Teto teórico: 1º lugar no ChromaDB e no BM25. |
| `~0.025 – 0.032` | Consenso forte entre busca semântica e lexical (ex.: `0.03101`). |
| `~0.017 – 0.024` | Consenso moderado entre os dois motores. |
| `0.015 – 0.01639` (`1/61`) | Apenas 1 motor no topo (teto isolado `~0.01639`; passa até ~6ª posição). |
| `< 0.015` | Descartado pelo limiar padrão (ou por `CHROMA_MAX_DISTANCE=0.45`, retornando `"não encontrei orientação na base"`). |

Veja mais detalhes na [documentação de arquitetura](../docs/architecture/README.md#como-interpretar-o-campo-score-rrf).

## Configuração e variáveis de ambiente

Para execução local fora do Docker, copie `backend/.env.example` para `backend/.env` (ou `.env.example` para `.env` na raiz quando rodar com Docker Compose):

| Variável | Uso | Padrão |
| --- | --- | --- |
| `MONGO_DB_SERVER` | URI do servidor MongoDB | `mongodb://localhost:27017` (local) / `mongodb://mongodb:27017` (Docker) |
| `MONGO_DB_USER` | Usuário do MongoDB | `fiap-pos-ia-user` |
| `MONGO_DB_PASSWORD` | Senha do MongoDB | `fiap-pos-ia-password` |
| `MONGO_DB_NAME` | Banco MongoDB usado pelas collections | `fiap-pos-ia-db` |
| `CHROMA_HOST` | Hostname do ChromaDB | `localhost` (local) / `chromadb` (Docker) |
| `CHROMA_PORT` | Porta HTTP do ChromaDB | `8000` |
| `CHROMA_COLLECTION` | Collection vetorial no ChromaDB | `guardia_protocolos` |
| `EMBEDDING_MODEL` | Modelo SentenceTransformer em CPU | `BAAI/bge-m3` (alternativa leve: `intfloat/multilingual-e5-base`) |
| `RERANKER_MODEL` | CrossEncoder opcional (vazio desabilita) | `""` |
| `RAG_DATA_DIR` | Diretório raiz dos PDFs e artefatos de ingestão | `../data` (local) / `/app/data` (Docker) |
| `RAG_IMAGES_DIR` | Diretório base servido por `/api/rag/images/*` | `../data/diagnostico` / `/app/data/diagnostico` |
| `RETRIEVAL_TOP_K` | Quantidade padrão de trechos retornados | `6` |
| `RETRIEVAL_MIN_SCORE` | Limiar mínimo de relevância RRF/reranker | `0.015` |
| `CHROMA_MAX_DISTANCE` | Distância cosseno máxima aceita no ChromaDB (corte semântico pré-fusão) | `0.45` |
| `RRF_K` | Constante `k` da fórmula Reciprocal Rank Fusion | `60` |
| `VLM_PROVIDER` / `VLM_MODEL` | Provedor/modelo de visão para F3 | `gemini` / `gemini-3.5-flash-lite` |
| `GOOGLE_API_KEY` | Chave Google AI Studio (necessária apenas para F3 real) | `""` |
| `LLM_FALLBACK_PROVIDERS` | Cadeia de failover | `groq,openrouter` |
| `VLM_MAX_RPM` | Limite de requisições por minuto ao VLM | `10` |

## Testes e qualidade de código

Requisitos: Python 3.13 e `uv`.

```sh
cd backend
uv sync --frozen --extra ingest --extra dev
uv run --no-sync ruff check src tests eval
uv run --no-sync pytest --cov=src --cov-report=term-missing
```

## Executar localmente pelo terminal

Inicie ao menos os bancos containerizados na raiz (`docker compose -f docker-compose.yaml up -d mongodb chromadb`) e depois rode o backend:

```sh
cd backend
cp .env.example .env
uv sync --frozen
uv run --no-sync python -m src.main
```

## Executar a ingestão e avaliação

### Via Docker Compose (`--profile ingest`)

Na raiz do repositório:

```sh
# 1) Construir imagem de ingestão (CPU-only)
docker compose -f docker-compose.yaml --profile ingest build ingest

# 2) Diagnóstico, normalização, Docling e filtro (F0–F2c)
docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
  uv run --no-sync python -m src.ingest.run --from f0 --to f2c

# 3) Triagem local pré-VLM sem chamadas de API (gera galeria em data/review/vlm_triage_gallery.html)
docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
  uv run --no-sync python -m src.ingest.run --from f3 --to f3 --vlm-dry-run

# 4) VLM real + geração do pacote de revisão (F3–F4 export)
# Confira se surgiu data/review/vlm_failures.json; reexecutar o comando reaproveita o cache.
docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
  uv run --no-sync python -m src.ingest.run --from f3 --to f4-export

# 5) Após preencher data/review/review_decisions.csv (status=approved|corrected e reviewed_by):
#    - No Linux, se precisar ajustar permissão: sudo chown -R "$USER:$USER" data/review
#    - Correções em arquivo: data/review/corrections/<block_id>.{json,mmd,md} (criada no f4-export)
#    - Aplicar revisão, chunkar e indexar (F4-apply–F6)
docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
  uv run --no-sync python -m src.ingest.run --from f4-apply --to f6
```

### Triagem avulsa de imagens e avaliação F8

```sh
# Triagem avulsa direta em data/diagnostico/images (custo $0)
cd backend
uv run --no-sync python -m src.ingest.vlm \
  --triage-dir ../data/diagnostico/images \
  --image-report ../data/diagnostico/image_report.csv \
  --out ../data/review

# Avaliação Recall@1/3/5 (com índice populado)
uv run --no-sync python eval/run_eval.py --out ../docs/eval_rag.md
```

## Profiling inicial dos datasets de ML

Para gerar um inventário das fontes CSV sem alterá-las nem mesclá-las, instale o extra de ML e execute a partir do diretório `backend`:

```sh
uv sync --extra ml --extra dev
uv run --extra ml python scripts/ml/00_profile_sources.py
```

O script grava contagens de classes, colunas, valores ausentes, duplicatas e alertas, além de gráficos exploratórios em `datasets/ml/reports/eda/`. O perfil preserva os rótulos originais; ele não confirma que as classes e unidades de fontes diferentes sejam compatíveis para treinamento.

Para preparar o benchmark inicial somente com o CSV da UCI, execute:

```sh
uv run --extra ml python scripts/ml/01_build_uci_benchmark.py
```

O script converte as unidades documentadas para °C e mg/dL, colapsa repetições idênticas e separa registros cujas mesmas features aparecem com rótulos conflitantes. O manifesto e os arquivos de auditoria ficam em `datasets/ml/processed/uci_benchmark/`; os dados brutos não são alterados.

Para gerar gráficos do benchmark preparado e comparar Random Forest com XGBoost:

```sh
uv run --extra ml python scripts/ml/02_generate_eda.py
uv run --extra ml python scripts/ml/03_train_compare_models.py --n-iter 30 --cv-folds 5
```

Os gráficos e relatórios da comparação, incluindo explicações SHAP globais e de um caso de alto risco, são gravados em `datasets/ml/reports/model_evaluation/<run_id>/`. O pipeline selecionado por validação cruzada e seus metadados ficam em `artifacts/ml/maternal-risk/<run_id>/`. O artefato atual é exploratório e não deve ser carregado por uma service de produção ou usado em decisões clínicas.
