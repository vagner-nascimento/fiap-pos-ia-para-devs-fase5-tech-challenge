# ADR-0004: Pipeline multimodal (Docling + PyMuPDF + VLM) e gate de revisão humana

- **Status:** Aceito
- **Data:** 2026-12-14

## Contexto

Os 3 PDFs oficiais do Ministério da Saúde combinam texto nativo, páginas rotacionadas em paisagem, tabelas nativas que atravessam páginas (separadas por faixas coloridas sem bordas horizontais), tabelas em imagem e fluxogramas embutidos. Erros numéricos em tabelas de dosagem representam alto risco clínico.

## Decisão

1. **Diagnóstico e normalização prévios com PyMuPDF (`diagnostico_pdf.py` + `normalize.py`):** detectar orientação aparente e rotacionar páginas uniformes antes do parsing, preservando `ORIENTACAO_MISTA` para inspeção humana e guardando `page` (base 1) + `page_label` (rótulo impresso).
2. **Parsing estrutural com Docling (`OCR off`):** extrair blocos tipados e tabelas nativas em Markdown com checagem cruzada contra PyMuPDF.
3. **União multipágina e filtro (`tables.py` + `filtro_blocos.py`):** unir tabelas contínuas com cabeçalho repetido sem fundir tabelas separadas por mudança de seção/título, validando colunas e sequências inteiras.
4. **VLM em 2 chamadas apenas em imagens (`vlm.py`):** (1) classificar e detectar rotação; (2) transcrever tabela→Markdown fiel ou fluxograma→Mermaid + `"se → então"` + descrição, com cache SHA-256, rate limit e failover.
5. **Gate IN-13 (`review.py`):** gerar pacote HTML/CSV em `data/review/`, persistir decisões em `rag_review_items` (MongoDB) e impedir que qualquer bloco `vlm` ou tabela de dosagem (`mg`, `g/h`, `mL`, `UI`, `dose`, `mcg`) entre no índice sem `reviewed=true`.

## Alternativas consideradas

- **OCR/VLM em todas as páginas:** descartado pelo custo, latência e cota de API gratuita.
- **Chunking por texto cru (PyPDF/RecursiveCharacterTextSplitter):** descartado por destruir tabelas e fluxogramas.

## Consequências

- **Positivas:** preservação integral de tabelas/fluxogramas e rastreabilidade humana sobre números clínicos.
- **Negativas:** exige etapa manual de revisão (Fase F4) antes da publicação de um novo índice.
