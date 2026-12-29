# Relatório de Diagnóstico e Ingestão dos 3 PDFs (F0–F6)

**Manifesto ativo:** `idx_20261221_130939_0461953f` · **Modelo de embeddings:** `BAAI/bge-m3` · **Total indexado:** **1.950 chunks** (`1.896` nativos + `54` via VLM revisados)

---

## 1. Diagnóstico F0 (`backend/scripts/diagnostico_pdf.py`)

Fonte: `data/diagnostico/page_report.csv`, `image_report.csv` e `tabelas_multipagina.json`.

| Documento (`doc_id`) | Arquivo | Páginas | `needs_review` | Tabelas nativas (págs.) | Figuras candidatas (págs.) | Tabelas multipágina (pares) | Págs. escaneadas | Texto deitado (págs.) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `MS_PRENATAL_BAIXO_RISCO_2013` | `atencao_pre_natal_baixo_risco.pdf` | 320 | 89 | 54 | 23 | 15 | 2 | 3 |
| `MS_ALTO_RISCO_2022` | `manual_gestacao_alto_risco.pdf` | 694 | 101 | 117 | 39 | 10 | 39 (+4 OCR) | 1 |
| `MS_CADERNETA_GESTANTE` | `Caderneta brasileira da gestante.pdf` | 108 | 34 | 12 | 18 | 0 | 2 | 0 |
| **Total** | **3 PDFs** | **1.122** | **224** | **183** | **80** | **25** | **43 (+4 OCR)** | **4** |

### Classificação de imagens no F0 (`image_report.csv`, 9.182 registros)

| Documento | `decorativa_provavel` | `figura_candidata` | `imagem_com_texto_sobreposto` | `pagina_escaneada_provavel` | `pagina_escaneada_com_ocr` |
|---|---:|---:|---:|---:|---:|
| `MS_PRENATAL_BAIXO_RISCO_2013` | 8.971 | 47 | 15 | 2 | 0 |
| `MS_ALTO_RISCO_2022` | 2 | 40 | 6 | 39 | 4 |
| `MS_CADERNETA_GESTANTE` | 11 | 29 | 14 | 2 | 0 |

### Destaques das flags F0

- `MS_PRENATAL_BAIXO_RISCO_2013`: 15 pares de tabelas multipágina detectados (incluindo `[76, 77]` com `cabecalho+marcador` correspondente à Tabela 1 de IMC, rótulos impressos 75–76), 6 `TABELAS_PROVAVEIS_TEXTO`, 4 `PAGINA_MISTA_TABELA_E_FIGURA` e 4 `MUITO_VETOR_SEM_TABELA`.
- `MS_ALTO_RISCO_2022`: 10 pares de tabelas multipágina, 4 `PAGINA_MISTA_TABELA_E_FIGURA`, 1 `TABELAS_PROVAVEIS_TEXTO` e 39 páginas escaneadas + 4 com OCR.
- `MS_CADERNETA_GESTANTE`: 13 páginas `MUITO_VETOR_SEM_TABELA`, 1 `PAGINA_MISTA_TABELA_E_FIGURA` e 7 `SEM_TEXTO_NATIVO`.

---

## 2. Normalização F1 (`data/normalized/rotation_map.json`)

| Documento (`doc_id`) | Páginas | Páginas rotacionadas automaticamente | `needs_manual_review` |
|---|---:|---|---:|
| `MS_PRENATAL_BAIXO_RISCO_2013` | 320 | `[310, 311, 312]` | 0 |
| `MS_ALTO_RISCO_2022` | 694 | `[668]` | 0 |
| `MS_CADERNETA_GESTANTE` | 108 | nenhuma | 0 |

---

## 3. Triagem pré-VLM e Revisão Humana (F3–F4)

- **Triagem local custo zero (`data/review/vlm_triage_report.json`):** 192 figuras avaliadas → **134 descartadas localmente** (`119` por `dimensions_or_aspect`, `15` por `insufficient_ocr_text`) → **58 enviadas ao VLM**.
- **Saída VLM (0 falhas):** 54 blocos mantidos (`48` fluxogramas/figuras + `6` tabelas em imagem) e 4 descartadas como `decorativa`.
- **Revisão manual (Gate IN-13, `data/review/review_decisions.csv`):** **113/113** itens revisados (`status=corrected`, `0` sem `reviewed_by`), incluindo **10 correções Mermaid** em `data/review/corrections/*.mmd`.

---

## 4. Distribuição Final do Índice (`data/index/chunks.jsonl`)

| Documento (`doc_id`) | `text` | `table` | `figure` | Subtotal |
|---|---:|---:|---:|---:|
| `MS_PRENATAL_BAIXO_RISCO_2013` | 392 | 68 | 12 | 472 |
| `MS_ALTO_RISCO_2022` | 965 | 146 | 31 | 1.142 |
| `MS_CADERNETA_GESTANTE` | 313 | 18 | 5 | 336 |
| **Total** | **1.670** | **232** | **48** | **1.950** |
