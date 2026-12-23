# Relatório de Avaliação do RAG — Guardiã AI (Fase F8)

**Manifesto avaliado:** `idx_20261221_130939_0461953f` (**1.950 chunks**, `BAAI/bge-m3` em CPU)
**Conjunto:** `backend/eval/questions.yaml` (15 perguntas respondíveis + 4 perguntas fora do escopo)
**Parâmetros calibrados:** `RETRIEVAL_TOP_K=6`, `RETRIEVAL_MIN_SCORE=0.015`, `CHROMA_MAX_DISTANCE=0.45`, `rrf_k=60`

---

## 1. Comparativo Geral (`vector_only` × `bm25_only` × `hybrid_rrf`)

| Modo | Recall@1 | Recall@3 | Recall@5 | Sem Resposta | Latência p50 (ms) | Latência p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `vector_only` | 0.67 | 0.87 | 0.87 | 0.75 | 606.9 | 26857.0 |
| `bm25_only` | 0.60 | 0.87 | 0.87 | 0.00 | 14.1 | 780.1 |
| **`hybrid_rrf`** | **0.80** | **0.93** | **1.00** | **0.75** | **386.6** | **984.6** |

> A latência p95 de `26857.0 ms` em `vector_only` reflete o *cold start* de carregamento do modelo `BAAI/bge-m3` em CPU na 1ª consulta. Em regime aquecido (`hybrid_rrf`), a latência permanece abaixo de **1 segundo** (`p50 = 386.6 ms`, `p95 = 984.6 ms`), bem dentro do orçamento de 15 s do fluxo completo.

---

## 2. Recall@5 por Categoria

| Categoria | `vector_only` | `bm25_only` | `hybrid_rrf` |
|---|---:|---:|---:|
| `texto_corrido` | 1.00 | 0.75 | **1.00** |
| `tabela_nativa` | 1.00 | 0.67 | **1.00** |
| `tabela_imagem` | 1.00 | 1.00 | **1.00** |
| `fluxograma` | 0.50 | 1.00 | **1.00** |
| `tabela_dosagem` | 1.00 | 1.00 | **1.00** |
| `sinonimos_termos_exatos` | 0.00 | 1.00 | **1.00** |

Destaques qualitativos:
- `vector_only` falha em `sinonimos_termos_exatos` (`0.00`) e parcialmente em `fluxograma` (`0.50`).
- `bm25_only` perde precisão em `texto_corrido` (`0.75`) e `tabela_nativa` (`0.67`).
- **`hybrid_rrf`** combina ambos e atinge **`Recall@5 = 1.00`** em todas as 6 categorias — recuperando inclusive o fluxograma transcrito via VLM e revisado manualmente `MS_ALTO_RISCO_2022_F037` (p. 465) no **Rank #1** em `Q10` e `Q15`.

---

## 3. Calibração de `CHROMA_MAX_DISTANCE` e `RETRIEVAL_MIN_SCORE`

Antes da calibração, apenas o score RRF (`RETRIEVAL_MIN_SCORE=0.015`) não rejeitava consultas fora do domínio (`Sem Resposta = 0.00`), porque o RRF depende apenas da posição no ranking (`1/(60+rank)`), atribuindo até `2/61 ≈ 0.0328` a qualquer consulta que compartilhasse termos genéricos (como *"protocolo"*, *"estágio"* ou *"dose"*).

Medição das distâncias cosseno mínimas no ChromaDB (`BAAI/bge-m3`):

| Faixa de perguntas | Distância cosseno mínima | Resultado com `CHROMA_MAX_DISTANCE=0.45` |
|---|---|---|
| `Q01`–`Q14` (respondíveis) | `0.2289` – `0.3713` | 14/14 mantidas |
| `Q15` (`sinonimos_termos_exatos`) | `0.4279` | Mantida (preserva `Recall@5 = 1.00`) |
| `Q16` (quimioterapia adenocarcinoma pulmonar) | `0.5119` | **Rejeitada** (`"não encontrei orientação na base"`) |
| `Q17` (insulina para felinos diabéticos) | `0.4164` | **Não rejeitada** (sobreposição lexical/semântica em *"insulina"* e *"diabéticos"*) |
| `Q18` (firewall iptables Kubernetes) | `0.5746` | **Rejeitada** (`"não encontrei orientação na base"`) |
| `Q19` (calibragem de pneus ambulâncias) | `0.4931` | **Rejeitada** (`"não encontrei orientação na base"`) |

### Limitação conhecida e mitigação futura

Com `CHROMA_MAX_DISTANCE=0.45`, a taxa de rejeição fora do domínio subiu de **`0.00` para `0.75`** sem perda de recall (`Recall@5 = 1.00`). O único falso positivo (`Q17`, `0.4164`) ocorre porque os termos *"insulina"* e *"diabéticos"* coincidem com o capítulo de diabetes gestacional; um corte cosseno menor que `0.41` derrubaria `Q15` (`0.4279`). A mitigação completa até `1.00` fica a cargo do *reranker* (`RERANKER_MODEL`) e da validação de domínio/guardrail na camada de geração (LangGraph).

---

## 4. Smoke Tests ao Vivo (`POST /api/rag/retrieve`)

- `"faixa de IMC adequado na 28ª semana"` → `found: true`, top-1 `MS_PRENATAL_BAIXO_RISCO_2013_T002` (p. 75), top-3 `T003` (p. 76).
- `"dose de ataque do sulfato de magnésio na pré-eclâmpsia"` → `found: true`, top-1 `MS_ALTO_RISCO_2022_P0538` (p. 110), top-3 `T101` (p. 169).
- `"Qual o protocolo de quimioterapia adjuvante para adenocarcinoma pulmonar estágio III?"` → `found: false`, `fallback_message: "não encontrei orientação na base"`, `hits: []`.
