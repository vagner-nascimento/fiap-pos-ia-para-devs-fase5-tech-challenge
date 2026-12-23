# PRD — Ingestão de PDFs e RAG multimodal da Guardiã AI

**Versão:** 0.2 · **Data:** 14/12/2026 · **Público:** agente de código (e o grupo)
**Escopo:** pipeline de ingestão de 3 PDFs oficiais de protocolos médicos (com tabelas e imagens) e recuperação (RAG) para o nó "Consultar protocolos" do LangGraph e endpoints REST em `/api/rag/*`, rodando integralmente em containers Docker.
**Relação com o PRD principal:** detalha RF-07 (trechos, documento, página e seção citados), RF-09 e RF-12 do PRD "Guardiã AI – PRD e Jornada do Usuário". Não substitui aquele documento.
**Plano de execução:** [PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md](PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md)

---

## 0. Como usar este documento (instruções ao agente de código)

1. Leia as seções 1 a 5 antes de escrever código. A seção 5 registra decisões já tomadas: **não as reabra** sem pedir confirmação.
2. Execute as fases da seção 12 **na ordem** (P0, F0 a F8), uma por vez, seguindo o detalhamento técnico do [PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md](PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md). Cada fase tem entregáveis e critérios de aceite verificáveis.
3. Os scripts `diagnostico_pdf.py` e `filtro_blocos.py` **já existem e foram testados** em `backend/scripts/` (seção 4). Integre-os, não os reescreva. Mudanças neles exigem manter os testes passando. As dependências do antigo `requirements.txt` foram consolidadas em `backend/pyproject.toml` + `backend/uv.lock` usando `uv` (com extras `ingest` e `dev`).
4. Antes de declarar uma fase concluída, rode os testes dela. Não declare sucesso sem evidência (saída de teste, relatório).
5. Quando uma informação estiver em "Perguntas em aberto" (seção 14), **pergunte** ao usuário em vez de supor.
6. Convenções do projeto: Python 3.13, gerenciador `uv`, FastAPI com separação em camadas em `backend/src/` (`rest/routers → services → infra/rag + infra/database/repositories`, `PYTHONPATH=/app/src`), tipagem com type hints, contratos HTTP e configurações em Pydantic v2 / `pydantic-settings`, `pytest`, `ruff`. Sem chaves no código (variáveis de ambiente). Sementes fixas onde houver aleatoriedade. Testes automatizados **não** podem chamar rede/LLM (use fixtures e mocks).

---

## 1. Contexto e problema

A Guardiã AI é um copiloto de triagem de risco materno (apoio à decisão profissional, nunca substituição). O RAG deve responder com base em **protocolos oficiais** e **citar a fonte**.

Os 3 PDFs-alvo (localizados em `data/` na raiz do repositório, fora do versionamento Git) têm **tabelas** (inclusive de dosagens e cenários) e **imagens** (fluxogramas de procedimentos; algumas tabelas estão em imagem), além de páginas com **rotação** (paisagem). Chunking por texto puro destrói a relação linha/coluna das tabelas e a lógica dos fluxogramas, e erros de número em dosagens têm impacto clínico.

### Documentos-alvo da base de conhecimento (3 PDFs em `data/`)

| `doc_id` | Arquivo em `data/` | Documento oficial | Origem / Ano |
|---|---|---|---|
| `MS_PRENATAL_BAIXO_RISCO_2013` | `data/atencao_pre_natal_baixo_risco.pdf` | *Atenção ao Pré-Natal de Baixo Risco* (Caderno de Atenção Básica nº 32) | Ministério da Saúde, 2012/2013 |
| `MS_ALTO_RISCO_2022` | `data/manual_gestacao_alto_risco.pdf` | *Manual de Gestação de Alto Risco* | Ministério da Saúde, 2022 |
| `MS_CADERNETA_GESTANTE` | `data/Caderneta brasileira da gestante.pdf` | *Caderneta Brasileira da Gestante* | Ministério da Saúde (confirmar edição/ano na F0) |

### Fatos verificados sobre os PDFs (por amostra real e testes)

| Fato | Evidência |
|---|---|
| Texto é selecionável na maior parte dos documentos, inclusive tabelas nativas | Informado pelo usuário |
| Tabelas de dosagem são **mistas**: nativas e em imagem | Informado pelo usuário |
| Fluxogramas são **imagens embutidas** | Informado pelo usuário |
| Existem páginas em paisagem (rotação 90°) | Informado pelo usuário; caso ainda não medido nos PDFs completos |
| Amostra real: *Atenção ao Pré-Natal de Baixo Risco* (Caderno de Atenção Básica nº 32, MS, 2013, InDesign) — "Tabela 1 – Avaliação do estado nutricional da gestante segundo o IMC por semana gestacional" | PDF enviado |
| Essa tabela atravessa **2 páginas**: 28×5 na 1ª (cabeçalho + semanas 6–32) e 11×5 na 2ª (cabeçalho repetido + semanas 33–42); 37 linhas, sequência de semanas contígua 6→42 | Teste com PyMuPDF |
| Linhas da tabela são separadas por **faixas coloridas** (sem linhas horizontais): `find_tables` estratégia `lines` acerta, `lines_strict` **funde todas as linhas em uma célula** | Teste com PyMuPDF |
| Há marcadores textuais "continua" (abaixo da tabela, pág. 1) e "continuação" (acima, pág. 2) | Texto das páginas |
| Há nota de fonte logo após a tabela: "Fonte: (ATALAH et al., 1997, p. 1429-1436)" | Texto da pág. 2 |
| **Numeração:** o nome do arquivo de amostra dizia "páginas 76_77", mas o rótulo impresso é 75 e 76, e o índice no PDF era 1 e 2 | PDF enviado |

> Consequência de projeto: cada bloco/chunk guarda **o índice da página no PDF** (base 1) **e** o **rótulo impresso** da página. A UI cita o rótulo impresso; o código usa o índice.

---

## 2. Objetivos

1. Transformar os 3 PDFs em uma base de conhecimento recuperável, preservando **tabelas inteiras**, **fluxogramas como estrutura de decisão** e **proveniência** (documento, página, seção, método de extração).
2. Garantir **fidelidade numérica**: nenhuma tabela de dosagem ou bloco extraído por VLM entra no índice sem revisão humana registrada.
3. Entregar recuperação **híbrida** (BM25 + embeddings multilíngues) integrável ao nó "Consultar protocolos" do LangGraph e exposta via endpoints REST em `/api/rag/*` para consumo pelo frontend React e inspeção.
4. Permitir **auditoria**: cada resposta registra no MongoDB (`rag_audit_logs`) quais chunks foram usados, versão do documento, método de extração e se foi revisado.
5. Rodar **inteiramente em CPU e em containers Docker**, incluindo os bancos de dados (`mongodb` e `chromadb`), mantendo o container `backend` enxuto (sem Docling/VLM) e executando a ingestão por um serviço dedicado sob demanda (`--profile ingest`).

### Métricas de sucesso (metas a validar, não promessas)

| Métrica | Meta |
|---|---|
| Tabelas de dosagem e blocos `vlm` indexados com `reviewed=true` | 100% |
| Tabelas multipágina unidas corretamente (casos do conjunto de teste) | 100% |
| Recall@5 no conjunto de avaliação (seção 11) | ≥ 0,85 (hipótese; reportar o valor real) |
| Perguntas **sem resposta** na base respondidas com "não encontrei orientação" | 100% |
| Respostas com ao menos uma fonte citada (documento, página, trecho) | 100% |
| Ingestão completa e subida da stack reproduzíveis via Docker Compose | sim |

---

## 3. Fora do escopo

- Treinamento/ajuste de modelos de embedding ou de LLM.
- ColPali/ColQwen e qualquer abordagem que exija GPU.
- Cálculo/inferência clínica pela LLM; a LLM **não** reescreve números de tabelas e **não** prescreve.
- Ingestão de documentos além dos 3 PDFs definidos (a arquitetura deve permitir, mas não é entrega).
- Interface Streamlit (o projeto utiliza **React 19 + Vite + Nginx** em `frontend/`), modelos de ML e grafo LangGraph completo (cobertos no PRD principal); aqui ficam o pipeline de ingestão, os bancos containerizados, o serviço retriever e o contrato REST `/api/rag/*`.
- Análise de voz/transcrição (coberta no PRD principal).

---

## 4. Ativos existentes (já testados — integrar, não reescrever)

> **Ativos integrados em `backend/scripts/`:** `diagnostico_pdf.py` e `filtro_blocos.py` já estão presentes no repositório e são integrados pelo orquestrador `src.ingest.run` e por `src.ingest.filter_adapter`. O antigo `requirements.txt` está consolidado em `backend/pyproject.toml` + `backend/uv.lock`.

### 4.1 `backend/scripts/diagnostico_pdf.py` (PyMuPDF)

Diagnóstico prévio por página. Uso:

```bash
uv run --extra ingest python backend/scripts/diagnostico_pdf.py \
    data/atencao_pre_natal_baixo_risco.pdf \
    data/manual_gestacao_alto_risco.pdf \
    "data/Caderneta brasileira da gestante.pdf" \
    --out data/diagnostico --extract-images --previews --normalize
# depuração de páginas específicas (índice no PDF, base 1):
uv run --extra ingest python backend/scripts/diagnostico_pdf.py \
    data/atencao_pre_natal_baixo_risco.pdf --probe 76 77 --out data/diagnostico
```

Opções: `--table-strategy auto|lines|text` (padrão `auto`: `lines`, com fallback `text` só como "provável"), `--skip-drawings`, `--probe N...`.

Saídas: `page_report.csv`, `image_report.csv`, `report.json`, `tabelas_multipagina.json`, `images/`, `previews/`, `<doc>_normalizado.pdf`.

Flags por página (contrato estável):

| Flag | Significado |
|---|---|
| `TABELAS_NATIVAS_n` | n tabelas por linhas/retângulos com texto nativo |
| `TABELAS_PROVAVEIS_TEXTO_n` | n tabelas apenas pelo alinhamento de texto (baixa confiança) |
| `TABELA_CONTINUA_NA_PROXIMA` / `TABELA_CONTINUACAO_DA_ANTERIOR` | tabela que atravessa páginas (cabeçalho repetido + marcadores) |
| `FIGURAS_CANDIDATAS_n` | n imagens grandes com pouco texto (fluxograma ou tabela-imagem; o VLM decide) |
| `PAGINA_MISTA_TABELA_E_FIGURA` | tabela nativa e figura na mesma página |
| `ROTATE_DECLARADO_90/270`, `TEXTO_DEITADO_n`, `ORIENTACAO_MISTA`, `TEXTO_INCLINADO` | problemas de orientação |
| `PAGINA_ESCANEADA`, `PAGINA_ESCANEADA_COM_OCR`, `SEM_TEXTO_NATIVO` | página-imagem (com ou sem camada OCR) |
| `MUITO_VETOR_SEM_TABELA` | muitos desenhos vetoriais sem tabela detectada (diagrama vetorial ou tabela sem bordas) |

Pontos técnicos relevantes (verificados):
- Texto e imagens do PyMuPDF estão no espaço **sem rotação**; orientação aparente = `ângulo_do_texto − page.rotation`. Para deixar o texto na horizontal: `page.set_rotation(ângulo_do_texto mod 360)`. A normalização **não** gira páginas com `ORIENTACAO_MISTA`.
- Sem `--table-strategy`, `lines` é o padrão correto para tabelas com faixas coloridas.

### 4.2 `backend/scripts/filtro_blocos.py`

Filtra `blocks.jsonl` (campos `doc`, `page`, `type`, `text`, `level` opcional) em `blocks_kept.jsonl` e `blocks_dropped.jsonl` (com `drop_reason`). Camadas: moldura (rotulada e repetida em >30% das páginas), seções descartáveis até o próximo título de nível igual/superior (referências, bibliografia, agradecimentos, anexos, apêndice), páginas de expediente/ficha catalográfica nas primeiras 12 páginas, sumário, página só com título, blocos curtos (<40 caracteres), baixa proporção de letras, aparência de bibliografia e duplicados. **Tipos `table`, `figure`, `caption` nunca são cortados por tamanho.**
Limitação conhecida: a regra de duplicados remove textos idênticos de páginas diferentes (perde a citação da 2ª página); deve ser configurável.

### 4.3 Dependências via `backend/pyproject.toml` + `backend/uv.lock` (Python 3.13)

Em substituição ao `requirements.txt` avulso da versão 0.1, o projeto adota `backend/pyproject.toml` com `uv` (já utilizado em `backend/Dockerfile`) dividido em:
- **Dependências padrão (runtime `backend` enxuto):** `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `python-dotenv`, `pymongo`, `chromadb` (cliente HTTP), `rank-bm25`, `sentence-transformers`, `langgraph`, `langchain`, `langchain-core`, `langchain-community`, `langchain-google-genai`, `langchain-groq`, `langchain-openai`, com `torch` CPU (`https://download.pytorch.org/whl/cpu`).
- **Grupo/extra `ingest` (somente imagem `ingest` / execução offline):** `pymupdf`, `docling`, `langchain-text-splitters`, `pandas`, `numpy`.
- **Grupo `dev`:** `pytest`, `pytest-cov`, `ruff`.

**Atenção:** o índice CPU do PyTorch (`https://download.pytorch.org/whl/cpu`) deve ser configurado em `tool.uv.sources` / `tool.uv.index` e validado no primeiro build Docker da Fase P0 para evitar que o PyPI baixe pacotes CUDA (GBs).

---

## 5. Registro de decisões (não reabrir sem confirmação)

| # | Decisão | Motivo |
|---|---|---|
| D1 | Parsing por **layout** (Docling), não por texto cru | Preserva tabelas e estrutura; texto cru quebra linhas/colunas |
| D2 | PyMuPDF para diagnóstico, normalização de rotação, extração de bitmaps originais e checagem cruzada de tabelas | Rápido, sem GPU, dá sinal independente do Docling |
| D3 | **Normalizar a orientação antes do Docling** | Modelos de layout/tabela são treinados em páginas na vertical; tabela deitada sai embaralhada sem erro explícito |
| D4 | **OCR do Docling desligado** por padrão | Texto é nativo na maior parte; OCR/VLM só em regiões que sejam imagem/página escaneada |
| D5 | Tabela nativa = **1 chunk inteiro** em Markdown; se muito grande, quebrar por grupos de linhas **repetindo o cabeçalho**; incluir legenda, seção e notas/fonte | Mantém relação valor↔definição |
| D6 | **Tabelas multipágina são unidas** (cabeçalho repetido removido) antes de chunkar | Ex.: Tabela 1 (IMC) tem 37 linhas em 2 páginas |
| D7 | **VLM só em blocos de imagem** (não em todas as páginas) | Custo/limite do plano gratuito |
| D8 | VLM em 2 chamadas: (1) classificar + orientação; (2) transcrever tabela→Markdown fiel **ou** fluxograma→Mermaid/lista "se X → então Y" + parágrafo descritivo | Separa decisão de tratamento; chamada 1 é barata |
| D9 | **Revisão manual obrigatória** de todo bloco `vlm` e de toda tabela de dosagem antes de indexar | Erro numérico é o pior cenário; apenas 3 PDFs, é viável |
| D10 | Indexação **multi-vetor/parent–child**: indexa texto derivado (legenda, cabeçalhos, descrição, resumo); envia à LLM o conteúdo **completo**; a UI mostra a imagem/página original | Embedding de tabela numérica é fraco; a busca precisa de texto descritivo |
| D11 | Recuperação **híbrida** BM25 + embeddings multilíngues; reranker opcional | Termos exatos (fármacos, "pré-eclâmpsia grave", valores) falham em embedding puro |
| D12 | Embeddings padrão **`BAAI/bge-m3`** (configurável via env para `intfloat/multilingual-e5-base` se faltar RAM); banco vetorial em **container dedicado `chromadb`** (`chromadb/chroma`, porta `8000`) + **MongoDB 7** (`mongodb`, já existente no Compose) para metadados, chunks (`rag_chunks`), manifestos (`rag_manifests`), revisão (`rag_review_items`) e auditoria (`rag_audit_logs`); **BM25** carregado em memória a partir de `rag_chunks` | Arquitetura 100% containerizada alinhada ao stack do projeto; evita índice vetorial acoplado a arquivo local único no container da API |
| D13 | **Tudo em CPU e containerizado**; `backend` roda imagem **enxuta** (somente runtime RAG/API, sem Docling/PyMuPDF/VLM); ingestão pesada roda em serviço dedicado `ingest` sob demanda via **Docker Compose profile (`--profile ingest`)**, gravando no `chromadb`, no `mongodb` e em `./data` (imagens para UI) | Mantém subida rápida da aplicação (`start_app.sh`) e respeita isolamento de dependências |
| D14 | LLM/VLM configuráveis por variável de ambiente. Preferência: **Gemini (AI Studio)** principal (aceita imagem), **Groq** como reserva de texto, **OpenRouter/Mistral** terceira opção; clientes compatíveis com API OpenAI mudam só `base_url`/chave/modelo | Planos gratuitos, failover |
| D15 | A LLM **cita tabelas/linhas literalmente** e nunca reescreve números; fraseia como "o protocolo *X*, p. *Y*, indica…", nunca como conduta | Guardrail do edital e do PRD principal |
| D16 | Sem trecho acima do limiar de relevância → resposta "não encontrei orientação na base" | Guardrail do PRD principal |
| D17 | Cada chunk guarda **índice de página no PDF** e **rótulo impresso** | Evidência de divergência (arquivo vs. rótulo impresso vs. índice PDF) |
| D18 | Dados de testes unitários são **sintéticos** ou trechos curtos; os **3 PDFs oficiais em `data/*.pdf` não vão para o Git** (`.gitignore`) | Licença, tamanho (~48 MB) e governança de repositório |
| D19 | **Escopo documental fechado nos 3 PDFs do Ministério da Saúde** presentes em `data/`: Pré-Natal de Baixo Risco (CAB 32), Manual de Gestação de Alto Risco (2022) e Caderneta Brasileira da Gestante | Adicionados pelo grupo em `data/` para cobertura completa do pré-natal ao alto risco |
| D20 | **Python 3.13** unificado entre `backend/Dockerfile`, `backend/Dockerfile.ingest` e `backend/pyproject.toml` | Impacto zero verificado nas dependências atuais (`uv.lock` compatível) e wheels CPU estáveis para Docling, PyMuPDF, ChromaDB e PyTorch (evita bloqueio do `onnxruntime` no Python 3.15) |
| D21 | **Organização de código no padrão em camadas de `backend/src/`** (`rest/routers → services → infra/rag + infra/database/repositories`, `models/{rest,database}`, `mappers`, `ingest/`) em vez de `src/guardia/` | Aderência à arquitetura existente do backend FastAPI (`PYTHONPATH=/app/src`, auto-registro de routers) |
| D22 | **Exposição via API REST `/api/rag/*`** (`POST /api/rag/retrieve`, `GET /api/rag/manifest`, `GET /api/rag/images/{image_path:path}`) além da interface Python `rag_service` para o nó do LangGraph; frontend do projeto é **React + Nginx** (não Streamlit) | Permite consumo direto pela UI React (inclusive exibição de imagens originais das páginas/tabelas) e por testes de integração |
| D23 | **Revisão manual híbrida (F4):** geração de pacote visual em `data/review/` (HTML lado a lado imagem × transcrição + CSV/JSON de decisões) e importação das decisões revisadas para o MongoDB (`rag_review_items`) | Ergonomia visual para revisão humana sem precisar construir tela administrativa complexa, mantendo trilha auditável no banco |
| D24 | **Heurística do gate IN-13 para dosagens:** tabelas contendo palavras-chave clínicas/posológicas (`mg`, `g/h`, `mL`, `UI`, `dose`, `mcg`, case-insensitive com limites de palavra) + 100% dos blocos `extraction_method=vlm` exigem `reviewed=true` | Critério objetivo, determinístico e testável sem depender de curadoria prévia externa |

---

## 6. Arquitetura do pipeline e containers

### 6.1 Topologia Docker

```
┌────────────────────────────────────────────────────────────────────────────┐
│ Docker Compose (rede interna padrão)                                       │
│                                                                            │
│  [frontend:8080] ──(/api/*)──► [backend:3000]                              │
│   React 19 + Nginx              FastAPI (Python 3.13 enxuto)               │
│                                   │            │                           │
│                                   │            ├──► [chromadb:8000]        │
│                                   │            │     (vetores / HNSW)      │
│                                   │            │     vol: chromadb_data    │
│                                   │            │                           │
│                                   ▼            ▼                           │
│                              [mongodb:27017] ◄────── [ingest] (profile)    │
│                               MongoDB 7                Python 3.13 +       │
│                               vol: mongodb_data        Docling/PyMuPDF/VLM │
│                                                        monta ./data        │
└────────────────────────────────────────────────────────────────────────────┘
```

### 6.2 Fluxo de dados do pipeline

```
3 PDFs originais (data/*.pdf)
  └─► [F0] Diagnóstico (backend/scripts/diagnostico_pdf.py) ──► page_report.csv, flags, imagens
        └─► [F1] Normalização de orientação ──► <doc>_normalizado.pdf + rotation_map.json
              └─► [F2] Parsing de layout (Docling, OCR off) ──► blocks.jsonl (texto, títulos, tabelas nativas, figuras)
                    ├─► [F2b] União de tabelas multipágina
                    ├─► [F2c] Filtro de blocos (backend/scripts/filtro_blocos.py) ──► blocks_kept / blocks_dropped
                    └─► [F3] VLM nas imagens (classificar → transcrever/converter) ──► blocks_vlm.jsonl (cache)
                          └─► [F4] Revisão manual (data/review/ + MongoDB rag_review_items) ──► blocks_reviewed.jsonl
                                └─► [F5] Chunking tipado + metadados ──► chunks.jsonl
                                      └─► [F6] Índice (ChromaDB container + MongoDB rag_chunks/rag_manifests)
                                            └─► [F7] Retriever híbrido (Chroma + BM25 em memória) ──► LangGraph + /api/rag/*
                                                  └─► [F8] Avaliação de recuperação (backend/eval/run_eval.py)
```

### 6.3 Estrutura de repositório adotada

```text
.
├── docker-compose.yaml                   # frontend, backend, mongodb, chromadb + service ingest (profile)
├── .gitignore                            # ignora data/*.pdf e artefatos intermediários pesados
├── data/
│   ├── *.pdf                             # os 3 PDFs oficiais (não versionados no git)
│   ├── normalized/                       # saída F1
│   ├── diagnostico/                      # saída F0 (inclui images/ e previews/ servidos via /api/rag/images)
│   ├── blocks/                           # saída F2/F2b/F2c/F3
│   ├── review/                           # pacote HTML + CSV/JSON da F4
│   ├── cache/                            # cache VLM por hash (F3)
│   └── index/                            # chunks.jsonl e manifest.json de backup/auditoria local
├── frontend/                             # React 19 + Vite + Nginx (já existente)
├── docs/
│   ├── prd/                              # PRD e plano de implementação
│   ├── architecture/                     # visão geral e diagramas de arquitetura (README.md)
│   └── adr/                              # Architecture Decision Records (0001..0006+)
└── backend/
    ├── Dockerfile                        # Python 3.13-slim enxuto (somente runtime API/RAG)
    ├── Dockerfile.ingest                 # Python 3.13-slim + PyTorch CPU + Docling + PyMuPDF
    ├── pyproject.toml                    # dependências padrão, extra [ingest] e grupo [dev]
    ├── uv.lock                           # lockfile reproduzível
    ├── scripts/
    │   ├── diagnostico_pdf.py            # ativo existente integrado na F0
    │   └── filtro_blocos.py              # ativo existente integrado na F2c via filter_adapter.py
    ├── prompts/                          # prompts versionados (vlm_classify_v1.md, vlm_table_v1.md, vlm_flowchart_v1.md)
    ├── eval/
    │   ├── questions.yaml                # 15–20 perguntas cobrindo os 3 PDFs
    │   └── run_eval.py                   # script de avaliação Recall@1/3/5
    ├── tests/                            # pytest (unitários + integração sem rede)
    └── src/
        ├── main.py                       # carrega .env e inicia Uvicorn na porta 3000
        ├── server.py                     # FastAPI + lifespan (MongoDB, ChromaDB, BM25) + /api
        ├── observability/logger.py
        ├── rest/routers/
        │   ├── __init__.py               # auto-descoberta de routers
        │   ├── health.py                 # GET /api/health (MongoDB + ChromaDB)
        │   └── rag.py                    # POST /api/rag/retrieve, GET /api/rag/manifest, GET /api/rag/images/*
        ├── models/
        │   ├── rest/rag.py               # RetrieveRequest, HitResponse, RetrieveResponse, ManifestResponse
        │   └── database/rag.py           # modelos MongoDB (chunks, manifests, review_items, audit_logs)
        ├── mappers/rag_mapper.py         # conversões DB/domínio ↔ REST
        ├── services/rag_service.py       # retrieve(), format_citations(), guardrails, auditoria
        ├── infra/
        │   ├── database/
        │   │   ├── mongodb_client.py     # cliente MongoDB existente
        │   │   └── repositories/
        │   │       ├── rag_chunk_repository.py
        │   │       ├── rag_manifest_repository.py
        │   │       ├── rag_review_repository.py
        │   │       └── rag_audit_repository.py
        │   └── rag/
        │       ├── config.py             # RagSettings (pydantic-settings)
        │       ├── chroma_client.py      # wrapper chromadb.HttpClient
        │       ├── bm25_index.py         # índice BM25 em memória a partir de rag_chunks
        │       ├── embeddings.py         # BAAI/bge-m3 ou multilingual-e5-base (CPU)
        │       └── reranker.py           # reranker opcional
        └── ingest/
            ├── normalize.py              # F1
            ├── parse_docling.py          # F2
            ├── tables.py                 # F2b: união multipágina, Markdown, validadores
            ├── vlm.py                    # F3: classificação e transcrição (cache, rate limit, failover)
            ├── review.py                 # F4: pacote HTML/CSV + sincronização MongoDB + gate IN-13
            ├── chunk.py                  # F5
            ├── build_index.py            # F6: grava ChromaDB + MongoDB + manifest
            └── run.py                    # orquestrador CLI de ingestão completa/retomável
```

---

## 7. Contratos de dados e API

### 7.1 Bloco (`blocks.jsonl`, uma linha por bloco)

Compatível com `filtro_blocos.py` (`doc`, `page`, `type`, `text`, `level`).

```json
{
  "doc": "MS_PRENATAL_BAIXO_RISCO_2013",
  "block_id": "MS_PRENATAL_BAIXO_RISCO_2013_p0001_b014",
  "page": 1,
  "page_label": "75",
  "type": "table",
  "level": null,
  "text": "Tabela 1 – Avaliação do estado nutricional ...",
  "table_markdown": "| Semana gestacional | Baixo peso: IMC menor do que | ... |\n|---|---|...|",
  "bbox": [51.3, 221.8, 515.2, 670.6],
  "section_path": ["Atenção ao pré-natal", "Avaliação nutricional"],
  "image_path": null,
  "extraction_method": "native",
  "rotation_applied": 0,
  "confidence": null,
  "reviewed": false,
  "reviewed_by": null,
  "flags": ["TABELA_CONTINUA_NA_PROXIMA"]
}
```

- `type`: `text | title | table | figure | caption | list_item | page_header | page_footer`.
- `extraction_method`: `native | vlm | ocr`.
- Para `figure` classificada como fluxograma: `flow_mermaid`, `flow_steps` (lista "se X → então Y") e `description`.
- Para `figure` classificada como tabela: `table_markdown` (transcrição do VLM) e `vlm_confidence`.
- `bbox` e `page` no espaço da página **normalizada**; `page` é o índice no PDF original (base 1).

### 7.2 Chunk (`chunks.jsonl` e collection `rag_chunks` no MongoDB)

```json
{
  "chunk_id": "MS_PRENATAL_BAIXO_RISCO_2013_T001",
  "doc": "MS_PRENATAL_BAIXO_RISCO_2013",
  "title": "Atenção ao Pré-Natal de Baixo Risco",
  "institution": "Ministério da Saúde",
  "year": 2013,
  "version": "1.0",
  "source_url": "...",
  "type": "table",
  "page_start": 1,
  "page_end": 2,
  "page_labels": ["75", "76"],
  "section_path": ["..."],
  "caption": "Tabela 1 – Avaliação do estado nutricional ...",
  "text_for_index": "legenda + cabeçalhos + seção + frase de referência no texto",
  "content": "<tabela completa em Markdown + nota 'Fonte: ...'>",
  "image_paths": ["diagnostico/images/p0001.png", "diagnostico/images/p0002.png"],
  "extraction_method": "native",
  "reviewed": true,
  "reviewed_by": "revisor_1",
  "rotation_applied": 0,
  "row_count": 37
}
```

- `text_for_index` é o que vai para BM25 e para o embedding armazenado no ChromaDB; `content` é o que vai à LLM; `image_paths` são caminhos relativos à raiz de `RAG_IMAGES_DIR` servidos pelo endpoint `/api/rag/images/{image_path}` para a UI.
- Chunks de texto corrido: 500–800 tokens, sobreposição 80–120, quebra por seção/subtítulo, nunca no meio de lista/critério.
- Chunks de fluxograma: `content` = Mermaid + lista "se → então" + descrição; `image_paths` = bitmap original.

### 7.3 Persistência em bancos containerizados e contratos REST

#### Collections MongoDB (`MONGO_DB_NAME`, default `fiap-pos-ia-db`)

| Collection | Propósito | Chave / Índices principais |
|---|---|---|
| `rag_chunks` | Armazena os chunks completos (`content`, `text_for_index`, metadados, `image_paths`, `reviewed`) para consulta pelo `backend` e carga do índice BM25 em memória | `chunk_id` (único), `doc`, `type`, `reviewed` |
| `rag_manifests` | Histórico de versões do índice gerado (`manifest_id`, documentos e hashes SHA-256, modelo de embedding, data, contagem por tipo, status `active`) | `manifest_id` (único), `active`, `created_at` |
| `rag_review_items` | Registro das decisões humanas da Fase F4 (`block_id`, `doc`, `page`, `is_dosage`, `extraction_method`, `status`, `reviewed_by`, `reviewed_at`, `corrected_content`, `notes`) | `block_id` (único), `doc`, `status` |
| `rag_audit_logs` | Log imutável de cada consulta RAG (`trace_id`, `timestamp`, `query`, `k`, `hits` com `chunk_id/doc/version/extraction_method/reviewed/page_labels/score`, `manifest_id`, `fallback_triggered`) | `trace_id`, `timestamp` |

#### ChromaDB (`CHROMA_COLLECTION`, default `guardia_protocolos`)

- Armazena `ids` (`chunk_id`), `documents` (`text_for_index`), `embeddings` (gerados pelo modelo configurado em `EMBEDDING_MODEL`) e `metadatas` filtráveis (`doc`, `type`, `page_start`, `page_end`, `extraction_method`, `reviewed`, `manifest_id`).

#### Endpoints REST (`backend/src/rest/routers/rag.py`, montados em `/api`)

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/api/rag/retrieve` | Recebe `{query, k?, doc_filter?, min_score?}`, executa busca híbrida (RRF), registra `rag_audit_logs` e retorna `hits`, `citations_text`, `found` (`bool`) e `fallback_message` |
| `GET` | `/api/rag/manifest` | Retorna o manifesto ativo (`rag_manifests`) com documentos indexados, versões, modelo de embedding e totais |
| `GET` | `/api/rag/images/{image_path:path}` | Serve de forma segura (sem *path traversal*) as imagens de páginas/tabelas em `RAG_IMAGES_DIR` |
| `GET` | `/api/health` | Estendido para retornar também o status do `chromadb` além do `mongodb` |

---

## 8. Requisitos funcionais

| ID | Requisito | Fase | Prioridade |
|---|---|---|---|
| IN-00 | Subir `mongodb`, `chromadb`, `backend` (Python 3.13 enxuto) e serviço `ingest` (`--profile ingest`) via `docker-compose.yaml`, mantendo `backend/pyproject.toml` + `uv.lock` | P0 | Alta |
| IN-01 | Rodar o diagnóstico nos **3 PDFs** em `data/` e gerar os relatórios (seção 4.1) | F0 | Alta |
| IN-02 | Gerar PDFs normalizados (texto na horizontal) e o mapa `rotation_map.json` por página; marcar páginas `ORIENTACAO_MISTA`/`TEXTO_INCLINADO` para tratamento manual | F1 | Alta |
| IN-03 | Para tabela em imagem rotacionada, o VLM informa a orientação e o recorte é girado antes da transcrição | F3 | Alta |
| IN-04 | Parsear com Docling (OCR off) gerando `blocks.jsonl` no contrato 7.1, com índice e rótulo impresso de página | F2 | Alta |
| IN-05 | Converter tabelas nativas para Markdown, incluindo legenda, seção e nota de fonte | F2 | Alta |
| IN-06 | Unir tabelas multipágina: mesmo cabeçalho normalizado, remover o cabeçalho repetido, concatenar linhas, registrar `page_start/page_end`; usar `tabelas_multipagina.json` e validar | F2b | Alta |
| IN-07 | Validador de tabela: número de colunas consistente; se a 1ª coluna for sequência inteira, checar continuidade; reportar anomalias | F2b | Média |
| IN-08 | Rodar `filtro_blocos.py` e produzir `blocks_dropped.jsonl` para auditoria; `drop de duplicados` configurável | F2c | Alta |
| IN-09 | VLM chamada 1: classificar cada imagem (`fluxograma | tabela | decorativa | outra`) e orientação; saída JSON validada por schema | F3 | Alta |
| IN-10 | VLM chamada 2: transcrever tabela→Markdown fiel (sem interpretar) ou converter fluxograma→Mermaid + lista "se → então" + descrição | F3 | Alta |
| IN-11 | Cache por hash (imagem + versão do prompt + modelo); temperatura 0; limite de requisições por minuto com espera/retentativa; failover de provedor | F3 | Alta |
| IN-12 | Gerar pacote de revisão visual em `data/review/` (HTML lado a lado + CSV/JSON); aplicar correções e persistir decisões na collection `rag_review_items` do MongoDB marcando `reviewed=true` | F4 | Alta |
| IN-13 | **Gate de indexação:** blocos `extraction_method=vlm` e tabelas detectadas como dosagem por heurística de palavras-chave (`mg`, `g/h`, `mL`, `UI`, `dose`, `mcg`) só entram no índice com `reviewed=true`; tabelas nativas sem dosagem entram com `reviewed="auto"` | F4/F5 | Alta |
| IN-14 | Comparar transcrição VLM com texto nativo da mesma região quando existir; divergência vira alerta no pacote de revisão | F4 | Média |
| IN-15 | Chunking tipado conforme 7.2 (tabela inteira; fluxograma inteiro; texto 500–800 tokens) | F5 | Alta |
| IN-16 | Construir índice: gravar embeddings (`BAAI/bge-m3` por padrão) no container **ChromaDB**, gravar chunks + manifesto (`rag_chunks`, `rag_manifests`) no **MongoDB** e salvar `data/index/manifest.json` com versão dos documentos, modelo de embedding, data e hash dos chunks | F6 | Alta |
| IN-17 | Retriever híbrido (reciprocal rank fusion entre ChromaDB e BM25 em memória), top-k configurável (padrão 6), reranker opcional, limiar de relevância configurável; retorna chunks com metadados de citação e grava `rag_audit_logs` | F7 | Alta |
| IN-18 | Serviço Python (`rag_service.retrieve(query, k) -> list[Hit]` e `format_citations(hits)`) utilizável pelo nó do LangGraph **e** endpoints REST `/api/rag/retrieve`, `/api/rag/manifest` e `/api/rag/images/{image_path}` | F7 | Alta |
| IN-19 | Executar o conjunto de avaliação (seção 11) e gerar relatório (recall@1/3/5, acertos por tipo, perguntas sem resposta) | F8 | Alta |
| IN-20 | Comando único para reconstruir o índice a partir de `data/` via container `ingest` (`docker compose --profile ingest run --rm ingest`) | F6 | Média |

---

## 9. Requisitos não funcionais e arquitetura Docker

- **CPU apenas:** todas as dependências (incluindo PyTorch CPU) rodam em CPU; ingestão completa documentada com tempos medidos; consulta (embedding da pergunta + busca Chroma/BM25 + RRF) em poucos segundos, dentro do orçamento de 15 s do fluxo completo do PRD principal.
- **Containers Docker obrigatórios:**
  - `frontend`: React 19 + Nginx (`:8080`).
  - `backend`: Python 3.13-slim **enxuto** (`:3000`), sem Docling/PyMuPDF/VLM; carrega BM25 em memória a partir do MongoDB e consulta o `chromadb` via HTTP.
  - `mongodb`: `mongo:7` (`:27017`) com volume `mongodb_data` e healthcheck.
  - `chromadb`: `chromadb/chroma` (`:8000`) com volume `chromadb_data` e healthcheck.
  - `ingest`: imagem separada (`backend/Dockerfile.ingest`, Python 3.13-slim + Docling + PyMuPDF + PyTorch CPU) ativada apenas com `--profile ingest`, montando `./data:/app/data`.
- **Reprodutibilidade:** sementes fixas, versões travadas (`uv.lock`), `rag_manifests` + `manifest.json` do índice.
- **Segurança de dados:** somente documentos públicos; nenhum dado pessoal; chaves só em variáveis de ambiente; `.env` e `data/*.pdf` no `.gitignore`.
- **Resiliência:** falha de provedor LLM/VLM → failover configurado; cache evita refazer chamadas; ingestão retomável (reprocessa só o que falta).
- **Auditabilidade:** logs estruturados (JSONL na ingestão + collection `rag_audit_logs` no MongoDB por consulta).
- **Privacidade das chamadas externas:** planos gratuitos podem registrar/usar prompts; enviar apenas documentos públicos e casos sintéticos; registrar essa limitação no relatório.

### Variáveis de ambiente

```dotenv
# Banco relacional/documental (padrão já existente no backend)
MONGO_DB_SERVER=mongodb://mongodb:27017
MONGO_DB_USER=fiap-pos-ia-user
MONGO_DB_PASSWORD=fiap-pos-ia-password
MONGO_DB_NAME=fiap-pos-ia-db

# Banco vetorial (container chromadb)
CHROMA_HOST=chromadb
CHROMA_PORT=8000
CHROMA_COLLECTION=guardia_protocolos

# LLM / VLM (ingestão e geração)
LLM_PROVIDER=gemini                          # gemini | groq | openai_compat
LLM_MODEL=gemini-3.5-flash
VLM_PROVIDER=gemini                          # gemini | openai_compat
VLM_MODEL=gemini-3.5-flash-lite
GOOGLE_API_KEY=
GROQ_API_KEY=
OPENAI_API_KEY=
OPENAI_BASE_URL=
LLM_FALLBACK_PROVIDERS=groq,openrouter
VLM_MAX_RPM=10                               # ajustar conforme cota do plano gratuito

# Embeddings e Retriever
EMBEDDING_MODEL=BAAI/bge-m3                  # alt.: intfloat/multilingual-e5-base
RAG_DATA_DIR=/app/data
RAG_IMAGES_DIR=/app/data/diagnostico
RETRIEVAL_TOP_K=6
RETRIEVAL_MIN_SCORE=0.015                    # calibrar na avaliação F8 (escala RRF/reranker)
```

---

## 10. Guardrails e comportamento da camada de recuperação

1. A LLM recebe apenas chunks recuperados; sem chunk acima do limiar → "não encontrei orientação na base".
2. Tabelas e valores são citados **literalmente** (linha/coluna), com formato "o protocolo *X*, p. *Y*, indica…". Proibido recomendar conduta, dose ou prescrição como orientação própria.
3. Extração por VLM exibe aviso "transcrito automaticamente e revisado por [nome]"; extração não revisada não chega ao índice (IN-13).
4. A UI React mostra, ao lado da resposta, a imagem da página/tabela original (servida via `/api/rag/images/...`, já girada para leitura) e o rótulo impresso da página.
5. O log de auditoria no MongoDB (`rag_audit_logs`) registra por consulta: `trace_id`, `chunk_id`, `doc`, `version`, `extraction_method`, `reviewed`, `page_labels`, `score` e `fallback_triggered`.
6. Consultas numéricas exatas (ex.: "faixa de IMC adequado na 28ª semana") devem devolver a **linha da tabela** literal; não calcular nem interpolar.

---

## 11. Plano de testes e avaliação

### 11.1 Testes automatizados (`pytest`, sem rede)

- **Diagnóstico:** PDFs sintéticos cobrindo tabela nativa, tabela sem bordas, rotação declarada e de conteúdo, figura grande + logo, página escaneada, página escaneada com OCR (fixtures em `backend/tests/fixtures/`).
- **Normalização:** após F1, `apparent_orientation == 0` nas páginas corrigidas; `ORIENTACAO_MISTA` não é girada.
- **União multipágina:** fixture com tabela em 2 páginas e cabeçalho repetido → 1 tabela com N linhas, sem cabeçalho duplicado; **caso de regressão:** tabelas distintas com o mesmo cabeçalho no topo da página **não** devem ser unidas.
- **Validador:** sequência de semanas 6→42 contígua; detectar linha faltante e coluna inconsistente.
- **Filtro:** capa/ficha, sumário, referências (descartadas) e capítulo seguinte na mesma página (mantido), tabelas nunca cortadas por tamanho.
- **Gate de indexação:** bloco `vlm` sem `reviewed=true` → não indexado; tabela com palavra-chave de dosagem sem `reviewed=true` → não indexada; tabela nativa sem dosagem → indexada com `reviewed="auto"`.
- **Cache VLM:** mesma imagem+prompt+modelo não chama o provedor duas vezes (mock).
- **Retriever, persistência e REST:** busca híbrida RRF com mocks de ChromaDB e MongoDB, gravação de `rag_audit_logs`, `POST /api/rag/retrieve`, `GET /api/rag/manifest`, bloqueio de *path traversal* em `GET /api/rag/images/...` e `GET /api/health` reportando MongoDB + ChromaDB.

### 11.2 Conjunto de avaliação de recuperação (`backend/eval/questions.yaml`)

15–20 perguntas cobrindo os **3 PDFs**, cada uma com `expected_chunk_ids` ou `expected_doc + expected_pages`. Cobertura mínima:

- perguntas respondidas por **texto corrido** (incluindo *Caderneta da Gestante* e *Manual de Alto Risco*);
- por **tabela nativa** (ex.: faixa de IMC por semana → Tabela 1; **incluir semanas 6–32 e 33–42** para testar a união multipágina);
- por **tabela que era imagem** (transcrita pelo VLM);
- por **fluxograma** (decisão que só existe na figura);
- por **tabela de dosagem**;
- **sem resposta** na base (3 a 4 perguntas, resposta esperada = não encontrado);
- formulações com sinônimos e termos exatos (nome de fármaco, "pré-eclâmpsia grave").

Reportar recall@1/3/5 por tipo e comparar **só vetorial × só BM25 × híbrido**. Ajustar chunking onde falhar e documentar no relatório técnico.

### 11.3 Verificação manual

Revisão de 100% das tabelas de dosagem e fluxogramas (F4), comparando número a número com a imagem original.

---

## 12. Plano de implementação por fases

> O detalhamento técnico de arquivos, comandos Docker, schemas e testes de cada fase está em [PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md](PLANO_IMPLEMENTACAO_ingestao_pdf_rag.md).

| Fase | Entregáveis | Critério de aceite |
|---|---|---|
| **P0 – Infra Docker & Deps** | `docker-compose.yaml` com `chromadb` e `ingest` (`--profile ingest`), `backend/Dockerfile` (Python 3.13 enxuto), `backend/Dockerfile.ingest`, `backend/pyproject.toml` + `uv.lock`, `.gitignore`, integração dos scripts em `backend/scripts/`, `docs/architecture/README.md` e ADRs iniciais em `docs/adr/` | `docker compose up -d --build` sobe `frontend`, `backend`, `mongodb` e `chromadb` saudáveis; `GET /api/health` ok; `pytest` passa; estrutura de arquitetura e ADRs criada |
| **F0 – Diagnóstico** | Rodar `diagnostico_pdf.py` nos 3 PDFs completos via container `ingest`; `docs/diagnostico.md` com resumo por flag e documento | Contagens documentadas para os 3 PDFs; páginas `needs_review` listadas; ano/edição da Caderneta confirmado |
| **F1 – Normalização** | `backend/src/ingest/normalize.py`, PDFs normalizados, `rotation_map.json` | Testes de orientação passam; páginas mistas listadas para tratamento manual |
| **F2 – Parsing & Tabelas** | `parse_docling.py`, `blocks.jsonl`, `tables.py` com união multipágina e validador | Tabela 1 (IMC) sai como **1 tabela de 37 linhas** (semanas 6–42 contíguas); rótulo impresso e índice de página corretos |
| **F2c – Filtro** | Integração de `backend/scripts/filtro_blocos.py`; relatório de descartados | Nenhum conteúdo clínico nos descartados (revisão humana de amostra) |
| **F3 – VLM** | `vlm.py`, prompts versionados em `backend/prompts/`, cache, rate limit, failover | Teste de cache; classificação e conversão em amostra de imagens reais; JSON validado por schema |
| **F4 – Revisão** | `review.py`, pacote HTML/CSV em `data/review/`, persistência em `rag_review_items` (MongoDB), gate IN-13, ADR `0004` | 100% dos blocos `vlm` e dosagens com `reviewed=true` no MongoDB antes do índice |
| **F5 – Chunking** | `chunk.py`, `chunks.jsonl` | Tabelas e fluxogramas nunca divididos (ou divididos repetindo cabeçalho); `text_for_index` ≠ `content` nos tipos table/figure |
| **F6 – Índice** | `build_index.py`, carga no `chromadb` e `mongodb` (`rag_chunks`, `rag_manifests`), `data/index/manifest.json` | Índice reconstruível com um comando (`docker compose --profile ingest run --rm ingest`); manifesto ativo no MongoDB |
| **F7 – Retriever & API** | `rag_service.py`, `infra/rag/*`, `repositories/*`, `rest/routers/rag.py`, ADR `0005` | Retorna citações completas; limiar funciona; integra ao LangGraph e responde em `/api/rag/*` com auditoria em `rag_audit_logs` |
| **F8 – Avaliação** | `backend/eval/questions.yaml`, `backend/eval/run_eval.py`, `docs/eval_rag.md` e consolidação final de `docs/architecture/` e `docs/adr/` | Recall@k reportado por tipo nos 3 PDFs; perguntas sem resposta tratadas; `RETRIEVAL_MIN_SCORE` calibrado; arquitetura e ADRs atualizados |

---

## 13. Riscos e mitigações

| Risco | Impacto | Mitigação |
|---|---|---|
| Número errado em tabela de dosagem (VLM/OCR) | Clínico e ético | Revisão manual obrigatória (D9/IN-13), comparação com texto nativo, citação literal, aviso na UI |
| Fluxograma convertido com lógica errada | Orientação incorreta | Revisão visual lado a lado; aviso "transcrito automaticamente" |
| Tabela multipágina quebrada/unida errado | Linhas perdidas ou duplicadas | Validador de continuidade; teste de regressão para cabeçalhos idênticos em tabelas distintas |
| Página em paisagem processada sem normalizar | Tabela embaralhada sem erro | Normalização antes do Docling; revisão de páginas mistas |
| Zero tabelas detectadas por PyMuPDF em PDF real | Falsa conclusão de que não há tabela | Detector visual do Docling é a fonte principal; PyMuPDF é checagem cruzada; usar `--probe` |
| Numeração de página divergente (arquivo × impressa × índice) | Citação errada | Guardar índice e rótulo impresso (D17) |
| Limite do plano gratuito do VLM | Ingestão incompleta | Cache, rate limit, retomada, failover |
| Documento desatualizado (ex.: pré-natal baixo risco é de 2012/2013) | Orientação desatualizada | Registrar ano/versão no `rag_manifests` e validar vigência/sobreposição com o Manual 2022 |
| Instalação de PyTorch com CUDA | Imagem Docker enorme | Índice CPU do PyTorch configurado no `uv` e validado na Fase P0 |
| Embedding fraco para tabelas numéricas | Recuperação falha | `text_for_index` descritivo (D10) + BM25 híbrido |
| Consumo de RAM de `BAAI/bge-m3` no container `backend` | OOM em máquinas com pouca RAM | Tornar `EMBEDDING_MODEL` configurável para `intfloat/multilingual-e5-base` via `.env` |
| Dependências mudam entre versões (Docling, parâmetros de OCR/exportação) | Quebra | Travar versões em `uv.lock`; confirmar nomes de parâmetros na versão fixada |

---

## 14. Perguntas em aberto (confirmar antes/durante a F0 e F4)

1. Qual a cota real de RPM (`VLM_MAX_RPM`) da chave Gemini (AI Studio) que será usada na execução da Fase F3?
2. Quem serão os revisores humanos responsáveis pela Fase F4 (para registro em `reviewed_by` no pacote de revisão e no MongoDB)?
3. Qual o resultado da execução completa de `diagnostico_pdf.py` (incluindo `--probe` com índices reais) nos 3 PDFs em `data/`, e qual a edição/ano impressa na *Caderneta Brasileira da Gestante*? (Será respondido na saída da Fase F0.)

---

## 15. Glossário

- **Índice da página (`page`):** posição no PDF, base 1. **Rótulo impresso (`page_label`):** número impresso na página.
- **Tabela nativa:** tabela com texto selecionável no PDF. **Tabela em imagem:** bitmap embutido.
- **Multi-vetor / parent–child:** indexar um texto derivado e recuperar o conteúdo original associado.
- **RRF:** reciprocal rank fusion, combinação de rankings BM25 e vetorial.
- **VLM:** modelo de visão-linguagem (ex.: Gemini com imagem).
- **Gate de indexação:** regra que impede indexar blocos não revisados.
