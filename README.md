# FIAP POS IA — Guardiã AI (Tech Challenge Fase 5)

Aplicação web e pipeline multimodal de RAG (*Retrieval-Augmented Generation*) para apoio à triagem de risco materno com base em protocolos oficiais do Ministério da Saúde. Toda a solução — frontend, API, bancos de dados e pipeline de ingestão — executa em containers Docker.

## Componentes

| Componente | Tecnologia | Acesso local |
| --- | --- | --- |
| Frontend | React 19, Vite (build) e Nginx | http://localhost:8080 |
| Backend | Python 3.13, FastAPI, Uvicorn e `uv` | http://localhost:3000 |
| Banco documental | MongoDB 7 (`mongodb_data`) | `mongodb://localhost:27017` |
| Banco vetorial | ChromaDB (`chromadb_data`) | http://localhost:8000 |
| Ingestão (`ingest`) | Python 3.13, PyMuPDF, Docling, RapidOCR, PyTorch CPU (`--profile ingest`) | Execução sob demanda |

O backend monta suas rotas sob `/api` (documentação OpenAPI em `http://localhost:3000/docs`). O Nginx do frontend encaminha `/api/*` para o serviço `backend` pela rede interna do Compose.

### Endpoints principais da API

| Método | Caminho | Descrição |
| --- | --- | --- |
| `GET` | `/api/health` | Status da API, MongoDB (`database`) e ChromaDB (`vector_store`). |
| `POST` | `/api/rag/retrieve` | Busca híbrida (ChromaDB + BM25 em memória via RRF) com citações literais e auditoria em `rag_audit_logs`. |
| `GET` | `/api/rag/manifest` | Metadados e versões do manifesto ativo do índice (`rag_manifests`). |
| `GET` | `/api/rag/images/{image_path}` | Serve imagens originais de páginas, tabelas e fluxogramas em `data/diagnostico/`. |

---

## Como subir a aplicação e o RAG

### 1. Pré-requisitos

- Docker Engine/Desktop com `docker compose` (plugin v2) ou `docker-compose` (standalone).
- Os 3 PDFs oficiais em `data/` (ignorados no Git via `.gitignore`):
  - `data/atencao_pre_natal_baixo_risco.pdf`
  - `data/manual_gestacao_alto_risco.pdf`
  - `data/Caderneta brasileira da gestante.pdf`
- Arquivo `.env` na raiz (opcional para subir a API; obrigatório com `GOOGLE_API_KEY` para rodar chamadas reais de VLM na etapa F3):

```sh
cp .env.example .env
```

> **Dica de cota (Gemini API):** `VLM_MODEL` já vem configurado por padrão como `gemini-3.5-flash-lite`, compatível com a cota gratuita diária (RPD) do Google AI Studio (`gemini-3.5-flash` possui limite bem mais restrito em contas gratuitas).

### 2. Subir os containers da aplicação (`frontend`, `backend`, `mongodb`, `chromadb`)

Na raiz do repositório:

```sh
sh start_app.sh
```

> Os scripts `start_app.sh`, `stop_app.sh` e `restart_app.sh` detectam automaticamente `docker compose` ou `docker-compose`. Se preferir, execute diretamente `docker compose -f docker-compose.yaml up -d --build` (ou `docker-compose -f docker-compose.yaml up -d --build`).

Verifique se os 4 serviços estão saudáveis:

```sh
docker compose -f docker-compose.yaml ps   # ou: docker-compose -f docker-compose.yaml ps
curl -s http://localhost:3000/api/health
```

> **Nota:** Antes de rodar a ingestão (passo 3/4), `POST /api/rag/retrieve` retorna `found: false` (`"não encontrei orientação na base"`) e `GET /api/rag/manifest` retorna `404`.

### 3. Construir a imagem de ingestão (`--profile ingest`)

Sempre que houver alterações em `backend/src/ingest/`, `backend/scripts/` ou `backend/prompts/`, reconstrua a imagem de ingestão (CPU-only):

```sh
docker compose -f docker-compose.yaml --profile ingest build ingest
# ou: docker-compose -f docker-compose.yaml --profile ingest build ingest
```

### 4. Executar o pipeline de ingestão e indexação do RAG (F0–F6)

Os comandos abaixo rodam dentro do container `ingest`, persistindo artefatos intermediários em `./data/` e populando `mongodb` e `chromadb`:

1. **Diagnóstico, normalização, parsing Docling, união multipágina e filtro (F0–F2c):**

   ```sh
   docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
     uv run --no-sync python -m src.ingest.run --from f0 --to f2c
   ```

2. **Triagem local pré-VLM sem custo de API (recomendado antes da F3):**
   Filtra imagens decorativas/borradas/sem texto via dimensões, variância Laplaciana, hash repetido e RapidOCR, gerando `data/review/vlm_triage_report.json` e a galeria visual `data/review/vlm_triage_gallery.html`.

   ```sh
   docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
     uv run --no-sync python -m src.ingest.run --from f3 --to f3 --vlm-dry-run
   ```

3. **Processamento VLM (F3) e exportação do pacote de revisão humana (F4):**
   Com `GOOGLE_API_KEY` configurada no `.env`:

   ```sh
   docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
     uv run --no-sync python -m src.ingest.run --from f3 --to f4-export
   ```

   Ao final, verifique se foi gerado `data/review/vlm_failures.json`. Se alguma imagem tiver falhado isoladamente (ex.: limite de taxa ou erro transitório), reexecute o mesmo comando acima — o cache em `data/cache/vlm/` reaproveita as imagens já concluídas e tenta apenas as pendentes.

4. **Revisão manual obrigatória (Gate IN-13):**
   Abra `data/review/review_package.html` no navegador, confira imagens × transcrições e preencha `status` (`approved` ou `corrected`) e `reviewed_by` em `data/review/review_decisions.csv`.

   - **Permissões no Linux:** como o container `ingest` executa como `root`, se houver erro de permissão ao editar `data/review/review_decisions.csv` ou salvar arquivos em `data/review/corrections/`, ajuste a posse dos arquivos gerados:

     ```sh
     sudo chown -R "$USER:$USER" data/review
     ```

   - **Pasta `data/review/corrections/`:** é criada automaticamente pelo `f4-export` (caso não exista, crie com `mkdir -p data/review/corrections`). O prompt do VLM e o sanitizador (`backend/src/ingest/mermaid.py`) já aplicam aspas duplas e `<br/>` automaticamente nos fluxogramas, reduzindo ajustes manuais. Quando algum item precisar de correção (`status=corrected` **e** `reviewed_by` preenchido), o estágio `f4-apply` aplica a correção nesta ordem de precedência:
     1. `data/review/corrections/<block_id>.json` — campos opcionais: `flow_mermaid`, `flow_steps`, `description`, `text`, `table_markdown`, `caption`, `source_note`;
     2. `data/review/corrections/<block_id>.mmd` — código Mermaid puro (ou com cercas ```` ```mermaid ````), substituindo `flow_mermaid`;
     3. `data/review/corrections/<block_id>.md` — Markdown de tabela (`table_markdown`) ou descrição (`description`/`text`);
     4. Coluna `corrected_content` diretamente no `data/review/review_decisions.csv`.

5. **Aplicar revisão, gerar chunks e indexar no ChromaDB + MongoDB (F4-apply → F6):**

   ```sh
   docker compose -f docker-compose.yaml --profile ingest run --rm ingest \
     uv run --no-sync python -m src.ingest.run --from f4-apply --to f6
   ```

6. **Recarregar o índice BM25 em memória no `backend` e testar o RAG:**

   ```sh
   docker compose -f docker-compose.yaml restart backend
   curl -s http://localhost:3000/api/rag/manifest
   curl -s -X POST http://localhost:3000/api/rag/retrieve \
     -H "Content-Type: application/json" \
     -d '{"query":"faixa de IMC adequado na 28ª semana"}'
   ```

### 5. Acompanhar logs e parar os containers

```sh
docker compose -f docker-compose.yaml logs -f
sh stop_app.sh       # preserva os volumes mongodb_data e chromadb_data
sh restart_app.sh    # reinicia com rebuild
```

Para remover também os volumes persistidos (`mongodb_data` e `chromadb_data`), execute `docker compose -f docker-compose.yaml down -v`.

---

## Documentação do projeto

- [Arquitetura do RAG e Ingestão](docs/architecture/README.md)
- [Registros de Decisão Arquitetural (ADRs)](docs/adr/README.md)
- [PRD — Ingestão de PDFs e RAG Multimodal](docs/prd/PRD_ingestao_pdf_rag.md)
- [Plano de Implementação do RAG](docs/prd/PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md)
- [Relatório Técnico Exploratório de ML](docs/reports/relatorio-tecnico-implementacao-ml.md)
- [Plano de EDA e Treinamento de ML](docs/plans/plano-unificacao-eda-e-treinamento-ml.md)
- [Plano de Execução — Próximas Fases](docs/plans/plano-execucao-proximas-fases.md)
- [PRD Principal e Jornada do Usuário](docs/Guardiã%20AI%20–%20PRD%20e%20Jornada%20do%20Usuário.md)
- [README do backend](backend/README.md)
- [README do frontend](frontend/README.md)
- [Documentação dos datasets](backend/datasets/REAME.md)
