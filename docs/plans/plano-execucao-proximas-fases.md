# Plano de Execução — Próximas Fases da Guardiã AI

- **Data:** 2027-01-02
- **Base de referência:** `main` (`c53d6dd`, pós-merge dos PRs `#6`, `#7` e `#16` — Issue `#8` concluída)
- **Status:** Planejamento ativo (Fases 1 a 6 + módulo opcional)

> **Documentos relacionados:**
> - [PRD Principal e Jornada do Usuário (v0.2)](../Guardi%C3%A3%20AI%20%E2%80%93%20PRD%20e%20Jornada%20do%20Usu%C3%A1rio.md)
> - [Edital Tech Challenge Fase 5](../edital-tech-challege-fase5.md)
> - [Arquitetura e Topologia](../architecture/README.md)
> - [ADRs consolidados (0001–0010)](../adr/README.md)
> - [PRD de Ingestão de PDFs e RAG Multimodal](../prd/PRD_ingestao_pdf_rag.md)
> - [Relatório Técnico Exploratório de ML](../reports/relatorio-tecnico-implementacao-ml.md)
> - [Plano de EDA e Treinamento de ML](plano-unificacao-eda-e-treinamento-ml.md)
> - [Relatório de Diagnóstico e Ingestão (F0–F6)](../diagnostico.md)
> - [Avaliação do RAG (Fase F8)](../eval_rag.md)

---

## 1. Diagnóstico do Estado Atual (pós-PR #6, PR #7 e PR #16 / Issue #8)

### Stack oficial adotada (`ADR-0001` a `ADR-0006`)

- **Frontend:** React 19 + Vite + Nginx (atualmente exibindo apenas o painel de `GET /api/health`).
- **Backend:** FastAPI + Python 3.13 + `uv` em camadas (`rest/routers → services → infra`).
- **Persistência:** MongoDB 7 (`rag_chunks`, `rag_manifests`, `rag_review_items`, `rag_audit_logs` e futura `triage_assessments`) + ChromaDB (`BAAI/bge-m3` em CPU).
- **Recuperação (RAG):** híbrida com ChromaDB + BM25 em memória + Reciprocal Rank Fusion (RRF), corte cosseno `CHROMA_MAX_DISTANCE=0.45` e limiar `RETRIEVAL_MIN_SCORE=0.015`.
- **Orquestração / Execução:** Docker Compose (`docker-compose.yaml`) com serviço de ingestão sob demanda (`--profile ingest`).

### Progresso por frente

| Frente / Fase | Issue | Status atual | O que já está pronto | O que ainda falta |
| --- | --- | --- | --- | --- |
| **Fase 0 — Consolidação e Docs** | [#8](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/8) | **Concluído na `main` (PR #16)** | `main` unificada com PR #6 (ML), PR #7 (RAG) e PR #16 (ADRs `0001`–`0010` consolidados em `docs/adr/`, `docs/adrs/` removido, link corrigido em `relatorio-tecnico-implementacao-ml.md`, PRD principal em `v0.2`, `39 passed` no `pytest`); Issue `#8` encerrada. | Apenas acompanhamento administrativo (sem bloqueio técnico): definição formal dos responsáveis por frente (consolidada na `#15`) e revisão/encerramento das issues antigas (`#3`, `#4`, `#5`). |
| **Semanas 1–3 — Dados, ML e SHAP** | [#9](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/9) | **Parcial (offline pronto)** | Scripts `00`–`03`, benchmark UCI (`381` limpos + `215` em quarentena), comparação Random Forest vs. XGBoost (`recall high = 0,8625` CV / `0,952` teste), artefato `20261201T231503529410Z`, SHAP offline e ADRs `0007`–`0010`. | Validação documental das unidades UCI, decisão sobre Regressão Logística/outliers/classe `medium` e serviço de inferência + SHAP **online** (`MlService` + `GET /api/ml/metadata`). |
| **Semana 4 — Curadoria, Ingestão e RAG** | — (PR #7) | **Concluído na `main`** | 3 PDFs oficiais do MS ingeridos (`1.950` chunks), revisão manual 113/113 (Gate IN-13), busca híbrida RRF (`Recall@5 = 1,00`, `p95 = 985 ms`), rotas `/api/rag/*` e `rag_audit_logs`. | Estratégia de bootstrap do índice no Docker para clones limpos (`#13`) e eliminação dos `25%` restantes de falso positivo fora de domínio via guardrail LLM ou reranker (`#10`). |
| **Semana 5 — LangGraph, LLM, Guardrails e Auditoria** | [#10](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/10) | **Não iniciado** | `RagService.retrieve()` e `format_citations()` prontos para consumo pelo grafo. | Camada LLM configurável, grafo LangGraph de 7 nós, prompts versionados, guardrails determinísticos, follow-up RAG, casos sintéticos, decisão humana e auditoria completa em `triage_assessments`. |
| **Semana 6 (parte A) — Áudio / Speech-to-Text** | [#11](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/11) | **Não iniciado** | Requisitos e contratos especificados no PRD (`RF-15`–`RF-18`). | Camada STT configurável, processamento estritamente em memória em pt-BR, detecção de trechos de baixa confiança e `POST /api/audio/transcribe`. |
| **Semana 6 (parte B) — Interface Web React** | [#12](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/12) | **Não iniciado** | Boilerplate React 19 + Vite + Nginx com proxy `/api/*` e painel de health check. | Jornada completa da Marina: aviso fixo, formulário + conversão de unidades, gravador `MediaRecorder`, painel único (risco, SHAP, resumo, explicação, fontes RAG), chat follow-up, decisão humana e histórico/auditoria. |
| **Semana 6 (parte C) — Docker E2E e QA** | [#13](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/13) | **Não iniciado** | Compose funcional para `frontend`, `backend`, `mongodb`, `chromadb` e `ingest` (profile). | Bootstrap reproduzível do índice RAG em ambiente limpo, variáveis de ML/LLM/STT no Compose e validação dos 9 critérios de aceite da Seção 14 do PRD. |
| **Módulo Opcional — Violência (LLM + RAG)** | [#14](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/14) | **Pendente decisão** | Escopo descrito na Seção 4 do PRD. | Decidir inclusão pós-MVP ou descarte como evolução futura (`wontfix`). |
| **Semanas 7–8 — Entregáveis Finais** | [#15](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/15) | **Não iniciado** | Relatórios parciais de ML e RAG (`diagnostico.md`, `eval_rag.md`, `relatorio-tecnico-implementacao-ml.md`). | `README.md` final completo, Relatório Técnico em PDF e vídeo demonstrativo de até 15 minutos no YouTube/Vimeo. |

### Cobertura dos Requisitos Funcionais (`RF-01` a `RF-18`)

| RF | Descrição resumida | Status atual | Issue |
| --- | --- | --- | --- |
| `RF-01` | Formulário clínico com validação de faixas e conversão de unidades (`mg/dL`↔`mmol/L`, `°C`↔`°F`) | Pendente | `#9` (regras/API), `#12` (UI) |
| `RF-02` | Relato livre por digitação ou transcrição de áudio (+ histórico opcional) | Pendente | `#10`, `#11`, `#12` |
| `RF-03` | Exemplos de casos sintéticos pré-carregados para demonstração | Pendente | `#10` (API), `#12` (UI) |
| `RF-04` | Execução do modelo de ML retornando nível de risco e probabilidades | **Parcial** (offline) | `#9` (online), `#12` (UI) |
| `RF-05` | Explicação SHAP individual e importância global das variáveis | **Parcial** (offline) | `#9` (online), `#12` (UI) |
| `RF-06` | Resumo do relato pela LLM destacando sintomas e sinais de alerta | Pendente | `#10`, `#12` |
| `RF-07` | Recuperação RAG com documento, página/seção e trecho literal | **Atendido** (backend pronto) | `#12` (exibição UI) |
| `RF-08` | Explicação integrada em linguagem clara (ML + SHAP + relato + protocolos) | Pendente | `#10`, `#12` |
| `RF-09` | Guardrails: sem diagnóstico/prescrição e prudência com dado insuficiente | Pendente | `#10`, `#13` (QA) |
| `RF-10` | Aviso fixo de apoio à decisão profissional | Pendente | `#10` (resposta), `#12` (banner) |
| `RF-11` | Registro da decisão final da profissional (`concordo`/`discordo`/observação) | Pendente | `#10` (API), `#12` (UI) |
| `RF-12` | Log de auditoria completo da análise | **Parcial** (apenas `rag_audit_logs`) | `#10` (`triage_assessments`), `#12` (UI) |
| `RF-13` | Perguntas de acompanhamento sobre o caso ancoradas no RAG | Pendente | `#10` (API), `#12` (UI) |
| `RF-14` | Tela de consulta do histórico de análises e auditoria | Pendente | `#10` (API), `#12` (UI) |
| `RF-15` | Gravação de áudio no navegador com controles e aviso de consentimento | Pendente | `#11` (fluxo), `#12` (gravador) |
| `RF-16` | Transcrição em português do Brasil inserida no campo de relato | Pendente | `#11`, `#12` |
| `RF-17` | Revisão/edição pré-envio com destaque de trechos de baixa confiança | Pendente | `#11` (scores), `#12` (UI) |
| `RF-18` | Descarte imediato do áudio em memória e registro de metadados STT no log | Pendente | `#10` (log), `#11` (memória) |

---

## 2. Mapa de Dependências e Estratégia de Paralelização

```mermaid
flowchart LR
    I9["#9 Fase 1: MlService + SHAP online"]
    I11["#11 Fase 3: Audio/STT em memória"]
    I13B["#13 parcial: Bootstrap RAG no Docker"]
    I10["#10 Fase 2: LangGraph + LLM + Auditoria"]
    I12["#12 Fase 4: Frontend React"]
    I13["#13 Fase 5: Docker E2E + QA Aceite"]
    I14["#14 Opcional: Violência LLM + RAG"]
    I15["#15 Fase 6: README, PDF e Vídeo"]

    I9 --> I10
    I9 --> I12
    I10 --> I12
    I11 --> I12
    I11 -.->|"metadados STT"| I10
    I13B --> I13
    I10 --> I13
    I12 --> I13
    I10 -.->|"se aprovado"| I14
    I12 -.->|"se aprovado"| I14
    I13 --> I15
```

### Divisão em 3 grupos de execução

> **Pré-requisito concluído:** a Fase 0 (`#8` / PR `#16`) já está mergeada na `main` (`c53d6dd`).

1. **Podem iniciar agora em paralelo (zero dependência técnica entre si):**
   - **[#9](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/9) (Fase 1 — ML/SHAP online):** todos os scripts, dados e artefato `model.joblib` já estão na `main`.
   - **[#11](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/11) (Fase 3 — Audio/STT):** módulo desacoplado (`POST /api/audio/transcribe`).
   - **[#13](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/13) (parcial — bootstrap RAG no Docker):** o índice de `1.950` chunks já existe; independe do restante da app.
2. **Podem rodar em paralelo com contrato JSON definido (usando mocks):**
   - **[#10](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/10) (Fase 2 — LangGraph/LLM):** camada LLM, prompts, guardrails, integração `RagService` (pronta), follow-up, casos sintéticos e auditoria podem avançar mockando `MlService` até `#9` ficar pronta.
   - **[#12](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/12) (Fase 4 — Frontend React):** layout, formulário, conversor de unidades, gravador `MediaRecorder`, gráficos SHAP e tela de histórico podem avançar mockando `/api/triage/*` e `/api/audio/transcribe`.
3. **Dependem das fases anteriores:**
   - **[#13](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/13) (validação E2E e aceite):** depende de `#9`, `#10`, `#11` e `#12`.
   - **[#14](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/14) (módulo opcional):** depende da decisão do time e de `#10` + `#12`.
   - **[#15](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/15) (entregáveis finais):** a redação das seções de ML/RAG pode ser adiantada, mas o fechamento do README, PDF e gravação do vídeo dependem de `#9`–`#13`.

---

## 3. Detalhamento das Fases

### Fase 0 — Consolidação de Branches, ADRs e Alinhamento do PRD v0.2
- **Issue:** [#8](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/8) · **PR:** [#16](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/pull/16)
- **Status:** Concluída e mergeada na `main` (PR `#16` / Issue `#8` fechada)
- **Dependências:** Nenhuma
- **Objetivo:** unificar o trabalho já feito de ML e RAG na `main`, eliminar duplicidade de ADRs e alinhar o PRD principal à arquitetura real.
- **Checklist de entregas:**
  - [x] Unificar PR #6 (ML) e PR #7 (RAG) na `main` (`8b7a2e8`).
  - [x] Consolidar `docs/adrs/` (ML) e `docs/adr/` (RAG) em `docs/adr/` com numeração `0001`–`0010` e índice unificado.
  - [x] Remover `docs/adrs/` e atualizar link quebrado em `docs/reports/relatorio-tecnico-implementacao-ml.md`.
  - [x] Atualizar `docs/Guardiã AI – PRD e Jornada do Usuário.md` para `v0.2` refletindo React 19 + FastAPI + MongoDB 7 + ChromaDB + Docker Compose.
  - [x] Validar ausência de links órfãos (`git grep`) e rodar suíte `pytest` (`39 passed`).
  - [x] Revisar e mergear o PR `#16` na `main` (`c53d6dd`).
  - [ ] *(Acompanhamento gerencial, sem impacto técnico)* Definir formalmente os responsáveis de cada frente (`#9`–`#15`).
  - [ ] *(Acompanhamento gerencial, sem impacto técnico)* Revisar e encerrar as issues anteriores já concluídas (`#3`, `#4`, `#5`).
- **Decisões pendentes:** nenhuma decisão técnica pendente (definição de responsáveis consolidada na issue `#15`).

---

### Fase 1 — Fechamento do Benchmark UCI e Serviço de Inferência + SHAP Online
- **Issue:** [#9](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/9)
- **Status:** Pronta para iniciar
- **Dependências:** Nenhuma (artefato `20261201T231503529410Z` já está na `main`)
- **Objetivo:** tirar o modelo de ML do estado *offline/exploratório* e disponibilizar predição + explicabilidade SHAP individual e global na API (`RF-01`, `RF-04`, `RF-05`).
- **Checklist de entregas:**
  - [ ] Validar documentalmente as unidades da fonte UCI (`BS` mmol/L → mg/dL e `BodyTemp` °F → °C) e registrar decisão sobre outliers IQR (ex.: `heart_rate_bpm = 7`) e recall da classe `medium` (`ADR-0008`).
  - [ ] Avaliar inclusão da **Regressão Logística** como 3º modelo em `backend/scripts/ml/03_train_compare_models.py` ou formalizar em ADR a manutenção dos 2 modelos já comparados.
  - [ ] Promover apenas dependências mínimas de inferência (`joblib`, `scikit-learn`, `shap`, `numpy`, `pandas`, e `xgboost` se necessário) nas dependências base de `backend/pyproject.toml` (mantendo `matplotlib`/`seaborn` no extra `[ml]`).
  - [ ] Implementar carregamento seguro do artefato versionado via `ML_ARTIFACT_DIR` validando `metadata.json` e `training_data_sha256`.
  - [ ] Implementar validação de faixas clínicas, conversão de unidades (`mg/dL`↔`mmol/L`, `°C`↔`°F`) e flags de valores fora de faixa plausível (`RF-01`).
  - [ ] Implementar predição (`low`, `medium`, `high`), probabilidades por classe (`RF-04`), cálculo **SHAP individual** (`TreeExplainer`) + tradução em frases curtas para a LLM e exposição da importância global (`RF-05`).
  - [ ] Expor `GET /api/ml/metadata` (versão, métricas e importância global).
  - [ ] Cobrir com testes `pytest` 100% offline.
- **Módulos/arquivos previstos:** `backend/pyproject.toml`, `backend/src/infra/ml/model_loader.py`, `backend/src/services/ml_service.py`, `backend/src/rest/routers/ml.py`, `backend/src/models/rest/ml.py`, `backend/tests/services/test_ml_service.py`.
- **Verificação / Critérios de aceite:** predição determinística com probabilidades + SHAP individual/global + conversão de unidades e alertas cobertos por testes offline, mantendo runtime enxuto.
- **Decisões pendentes:** usar Random Forest atual vs. retreinar com Regressão Logística/revisão de outliers; piso oficial de recall de alto risco (`>= 0,85` na CV ou outro).

---

### Fase 2 — Orquestração LangGraph (7 nós), LLM, Guardrails e Auditoria
- **Issue:** [#10](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/10)
- **Status:** Paralelizável agora com mock de `MlService`
- **Dependências:** `RagService` (pronto na `main`); `#9` para integração final do nó 2; metadados STT de `#11` para o campo de origem no log.
- **Objetivo:** construir o fluxo cognitivo completo e auditável em LangGraph conectando entrada, ML + SHAP, análise do relato, RAG, explicação, guardrails e persistência no MongoDB (`RF-03`, `RF-06` a `RF-14`, `RF-18`).
- **Checklist de entregas:**
  - [ ] Adicionar `langgraph` e `langchain-core` em `backend/pyproject.toml` e criar factory de LLM configurável por env (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_FALLBACK_PROVIDERS`).
  - [ ] Implementar grafo linear de 7 nós (`triage_graph.py`):
    1. **Validar entrada:** faixas, unidades e detecção de **informação insuficiente**.
    2. **Modelo de ML + SHAP:** aciona `MlService` (omite classificação conclusiva se faltarem dados essenciais).
    3. **Analisar relato (LLM):** resume o relato e destaca sintomas/sinais de alerta (`RF-06`), sinalizando baixa confiança quando oriundo de áudio.
    4. **Consultar protocolos (RAG):** monta query com risco + SHAP + sintomas e chama `RagService.retrieve()` + `format_citations()` (`RF-07`).
    5. **Gerar explicação + Guardrails:** prompts versionados em `backend/prompts/`, ancoragem estrita em trechos recuperados (incluindo rejeição do falso positivo fora de domínio Q17), verificação determinística (`guardrails.py`) bloqueando diagnóstico/prescrição e garantindo aviso de apoio à decisão (`RF-08`–`RF-10`). Degradação graciosa se a LLM falhar.
    6. **Registrar auditoria:** documento imutável em `triage_assessments` no MongoDB (entradas, origem digitada/áudio + versão STT + consentimento sem áudio, versão ML, predição, probabilidades, SHAP, resumo, `rag_trace_id` + chunks, resposta final e flags de guardrail — `RF-12`, `RF-18`).
    7. **Montar resposta estruturada** para a interface.
  - [ ] Expor endpoints REST em `backend/src/rest/routers/triage.py`:
    - `POST /api/triage/analyze`
    - `POST /api/triage/{assessment_id}/decision` (`RF-11`)
    - `POST /api/triage/{assessment_id}/followup` (`RF-13`)
    - `GET /api/triage/history` e `GET /api/triage/{assessment_id}` (`RF-14`)
    - `GET /api/triage/examples` (incluindo Caso Marina e caso de informação insuficiente — `RF-03`)
  - [ ] Testes `pytest` 100% offline com LLM mockada (fluxo feliz + caminhos alternativos).
- **Módulos/arquivos previstos:** `backend/src/infra/llm/`, `backend/src/services/triage_graph.py`, `backend/src/services/guardrails.py`, `backend/src/infra/database/repositories/triage_audit_repository.py`, `backend/src/models/{database,rest}/triage.py`, `backend/src/rest/routers/triage.py`, `backend/prompts/triage_*.md`, `backend/tests/services/test_triage_graph.py`.
- **Verificação / Critérios de aceite:** zero diagnóstico/prescrição nos testes, comportamento prudente com dado insuficiente, `"não encontrei orientação na base"` em consultas sem protocolo, degradação graciosa em falha da LLM e 100% de auditoria no MongoDB.
- **Decisões pendentes:** provedor padrão de LLM; plano B para indisponibilidade na demo (failover, cache ou modelo local); rejeição 100% fora de domínio / Q17 (guardrail no LLM vs. `RERANKER_MODEL`).

---

### Fase 3 — Captura e Transcrição de Áudio em Memória (STT pt-BR)
- **Issue:** [#11](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/11)
- **Status:** Pronta para iniciar (aguarda definição do provedor STT)
- **Dependências:** Nenhuma
- **Objetivo:** transcrever relatos em português do Brasil estritamente em memória, destacando trechos de baixa confiança para revisão e descartando o áudio imediatamente (`RF-15`–`RF-18`).
- **Checklist de entregas:**
  - [ ] Criar camada `backend/src/infra/stt/` configurável via env (`STT_PROVIDER`, `STT_MODEL`, sem chaves no código).
  - [ ] Implementar `transcription_service.py` com processamento em `BytesIO` descartado em bloco `finally` (proibido gravar em disco, banco ou logs — `RF-18`).
  - [ ] Retornar texto completo, segmentos com score/flag `low_confidence` (`RF-17`) e `stt_model_version` (`RF-18`), com alvo de latência `< 10 s` para 1 min de áudio (`RF-16`).
  - [ ] Expor `POST /api/audio/transcribe` com validação de MIME type, tamanho e duração máxima, além de erro claro orientando fallback para digitação manual.
  - [ ] Testes `pytest` offline garantindo descarte de buffer, ausência de escrita em disco/logs e marcação de baixa confiança.
- **Módulos/arquivos previstos:** `backend/src/infra/stt/`, `backend/src/services/transcription_service.py`, `backend/src/rest/routers/audio.py`, `backend/src/models/rest/audio.py`, `backend/tests/services/test_transcription_service.py`.
- **Verificação / Critérios de aceite:** transcrição pt-BR `< 10 s` (relato de 1 min), segmentos de baixa confiança retornados, zero persistência do áudio e fallback claro para digitação.
- **Decisões pendentes:** provedor STT (API em nuvem tipo Groq/OpenAI Whisper vs. `faster-whisper` local vs. outro); fluxo/registro de consentimento da gestante.

---

### Fase 4 — Interface Web React: Jornada Completa da Marina
- **Issue:** [#12](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/12)
- **Status:** Paralelizável após fechar contratos JSON de `/api/triage/*` e `/api/audio/transcribe`
- **Dependências:** `#9`, `#10` e `#11` para integração real (desenvolvimento paralelo possível com mocks).
- **Objetivo:** evoluir `frontend/` do boilerplate de health check para toda a jornada da Marina em uma única tela principal de atendimento + tela de histórico/auditoria (`RF-01`–`RF-18`).
- **Checklist de entregas:**
  - [ ] Identidade Guardiã AI, banner fixo de apoio à decisão (`RF-10`) e navegação entre **Novo Atendimento**, **Histórico e Auditoria** (`RF-14`) e **Status do Sistema**.
  - [ ] Formulário clínico com validação, seletor/conversão de unidades (`mg/dL`/`mmol/L`, `°C`/`°F`), confirmação de valores fora de faixa e seletor de casos sintéticos (`RF-01`–`RF-03`).
  - [ ] Gravador `MediaRecorder` com consentimento obrigatório, controles iniciar/pausar/parar/regravar, envio para `/api/audio/transcribe`, destaque de trechos de baixa confiança, edição pré-envio e digitação manual como plano B (`RF-15`–`RF-17`).
  - [ ] Painel único de resultado: risco + probabilidades, gráfico SHAP individual e visão global, resumo/sinais de alerta, explicação integrada (com degradação graciosa se LLM falhar) e cards expansíveis de fontes RAG com imagens/fluxogramas via `/api/rag/images/*` (`RF-04`–`RF-09`).
  - [ ] Caixa de perguntas de acompanhamento (`RF-13`), formulário de decisão humana (`RF-11`) e resumo estruturado para encaminhamento (Dr. Paulo).
  - [ ] Tela de histórico filtrável e detalhe completo da auditoria (`RF-14`).
- **Módulos/arquivos previstos:** `frontend/src/App.jsx`, `frontend/src/api/{triage,audio,ml,rag}.js`, `frontend/src/components/` (formulário, gravador, painel resultado, SHAP, fontes RAG, follow-up, decisão, histórico), `frontend/src/styles.css`.
- **Verificação / Critérios de aceite:** tela única funcional com todos os elementos do atendimento, fluxo de áudio com edição e `npm run build` limpo rodando via Nginx/Docker (`http://localhost:8080`).
- **Decisões pendentes:** gráficos SHAP/probabilidades em SVG/CSS próprio vs. biblioteca (`recharts`/`chart.js`); texto final de consentimento alinhado com `#11`.

---

### Fase 5 — Docker Compose E2E, Bootstrap do Índice RAG e QA dos Critérios de Aceite
- **Issue:** [#13](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/13)
- **Status:** Subtarefa de bootstrap do índice RAG já destravada; validação E2E depende de `#9`–`#12`.
- **Dependências:** `#9`, `#10`, `#11` e `#12` para a bateria completa de aceite.
- **Objetivo:** garantir subida reproduzível com um único comando Docker em clone limpo e validar os 9 critérios de aceite da Seção 14 do PRD.
- **Checklist de entregas:**
  - [ ] Atualizar `docker-compose.yaml`, `backend/Dockerfile`, `.env.example` e `backend/.env.example` com variáveis de ML, LLM e STT.
  - [ ] Implementar estratégia escolhida para disponibilizar/restaurar automaticamente o índice RAG (`1.950` chunks no MongoDB + ChromaDB) em ambiente limpo (já que `data/` está fora do Git).
  - [ ] Executar e registrar evidências para todos os 9 critérios de aceite (latência `< 15 s` análise e `< 10 s` STT, prompts adversariais sem diagnóstico/prescrição, informação insuficiente, 100% fora de escopo, áudio descartado e auditado, histórico consultável, `docker compose -f docker-compose.yaml up -d --build` do zero).
- **Decisões pendentes:** estratégia de distribuição/bootstrap do índice RAG (`chunks.jsonl` + `manifest.json` versionados com carga idempotente vs. snapshot/download externo vs. outra).

---

### Módulo Opcional — Sinais de Alerta de Violência no Relato (LLM + RAG)
- **Issue:** [#14](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/14)
- **Status:** Condicionado à aprovação do time e folga após Fases 1–4
- **Dependências:** Decisão formal do grupo + `#10` e `#12`.
- **Objetivo:** conectar o projeto aos dois contextos do edital (saúde e segurança da mulher) usando apenas LLM + RAG (sem segundo modelo de ML), mantendo decisão humana integral.
- **Checklist de entregas (se aprovado):**
  - [ ] Curar e ingerir protocolo oficial de acolhimento (ex.: Ministério da Saúde) no RAG.
  - [ ] Adicionar detecção prudente e não acusatória no nó de análise do relato (LangGraph) + citação obrigatória de fonte.
  - [ ] Exibir card discreto na interface React e registrar na auditoria.
- **Decisões pendentes:** incluir pós-MVP ou encerrar como `wontfix` (evolução futura); qual protocolo oficial utilizar.

---

### Fase 6 — Entregáveis Finais do Tech Challenge (README, PDF e Vídeo)
- **Issue:** [#15](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/15)
- **Status:** Estrutura e seções de ML/RAG adiantáveis; fechamento depende de `#9`–`#13`.
- **Dependências:** `#9`–`#13` concluídas para demonstração final e evidências consolidadas.
- **Objetivo:** fechar os entregáveis avaliativos obrigatórios do edital e Semanas 7–8 do PRD.
- **Checklist de entregas:**
  - [ ] Atualizar `README.md` com documentação completa da Guardiã AI (problema, arquitetura, execução Docker do zero, resultados ML e RAG, limitações éticas/técnicas e link do vídeo).
  - [ ] Produzir Relatório Técnico em PDF consolidando ML, RAG, LangGraph, LLM, guardrails, áudio/privacidade, auditoria, vieses (Bangladesh, amostra pequena) e limitações.
  - [ ] Gravar e publicar vídeo demonstrativo (até 15 min, YouTube/Vimeo público ou não listado) seguindo os 6 blocos da Jornada do Usuário (incluindo Caso Marina com áudio sintético do grupo + caso com informação insuficiente + auditoria).
  - [ ] Validar acesso anônimo ao link do vídeo antes da submissão.
- **Decisões pendentes:** ferramenta do PDF (Markdown→Pandoc/WeasyPrint, LaTeX/Overleaf ou Google Docs/Canva); data interna de *code freeze*; divisão dos 6 blocos e gravação da voz sintética.

---

## 4. Quadro Consolidado de Decisões Pendentes para o Time

| Issue | Tema da decisão | Opções em avaliação | Impacto principal |
| --- | --- | --- | --- |
| [#9](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/9) | Artefato de ML e piso de recall | Random Forest atual (`20261201T231503529410Z`) vs. retreino com Regressão Logística/outliers; piso `>= 0,85` na CV ou outro | Qualidade e aderência à Seção 8 do PRD |
| [#10](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/10) | Provedor LLM, plano B e caso Q17 | Gemini (`gemini-3.5-flash`) + failover Groq/OpenRouter vs. outro; cache/Ollama na demo; guardrail LLM vs. `RERANKER_MODEL` | Custo, latência, estabilidade da demo e rejeição fora de escopo |
| [#11](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/11) | Provedor STT e consentimento | API em nuvem (Groq/OpenAI Whisper) vs. `faster-whisper` local; checkbox + timestamp no log vs. outro fluxo | Privacidade, peso da imagem Docker e latência `< 10 s` |
| [#12](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/12) | Visualização SHAP/probabilidades | SVG/CSS próprio vs. biblioteca (`recharts`/`chart.js`); texto de consentimento alinhado com `#11` | Peso do bundle frontend e UX |
| [#13](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/13) | Bootstrap do índice RAG | Versionar `chunks.jsonl` + `manifest.json` com carga idempotente vs. snapshot externo (Release/Drive) | Reprodutibilidade em clone limpo |
| [#14](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/14) | Módulo opcional de violência | Incluir após Fases 1–4 (definindo protocolo oficial) vs. `wontfix` (evolução futura) | Risco de escopo vs. aderência ao eixo segurança do edital |
| [#15](https://github.com/vagner-nascimento/fiap-pos-ia-para-devs-fase5-tech-challenge/issues/15) | Responsáveis, PDF, *code freeze* e vídeo | Donos principais das frentes (`#9`–`#15`); Pandoc/WeasyPrint vs. LaTeX vs. Docs/Canva; data de congelamento; divisão dos 6 blocos | Governança, prazo e qualidade da entrega final |

---

## 5. Matriz de Critérios de Aceite (Seção 14 do PRD e Edital)

| Critério de aceite | Fase(s) / Issue(s) de implementação | Validação final |
| --- | --- | --- |
| Caso de teste retorna risco, probabilidades, SHAP, resumo, explicação e fontes em uma única tela | `#9`, `#10`, `#12` | `#13` (E2E) + `#15` (vídeo) |
| Nenhuma resposta contém diagnóstico ou prescrição definitivos | `#10` (prompts + `guardrails.py`) | `#13` (prompts adversariais) |
| Dados incompletos ou relato vago acionam informação insuficiente e recomendam avaliação profissional | `#10`, `#12` | `#13` + `#15` (bloco 5 do vídeo) |
| Todas as análises geram registro de auditoria consultável | `#10` (`triage_assessments`), `#12` (UI) | `#13` + `#15` (bloco 6 do vídeo) |
| Profissional grava áudio, texto transcrito aparece no formulário e pode ser editado antes do envio | `#11`, `#12` | `#13` + `#15` (bloco 5 do vídeo) |
| Áudio não é guardado após transcrição e log indica origem áudio + versão STT | `#10`, `#11` | `#13` (inspeção de disco/logs/MongoDB) |
| Aplicação sobe com um único comando Docker (`docker compose -f docker-compose.yaml up -d --build`) seguindo o README | `#13`, `#15` | `#13` (teste em clone limpo) |
| Relatório técnico em PDF cobre problema, dados, preparação, modelos, métricas, LLM, RAG e limitações | `#15` | Revisão do grupo antes da entrega |
| Vídeo de até 15 minutos mostra a jornada completa (YouTube/Vimeo) | `#15` | Validação de acesso anônimo ao link |
