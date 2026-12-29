# ADR-0005: Recuperação híbrida (RRF) e indexação parent–child

- **Status:** Aceito
- **Data:** 2026-12-14

## Contexto

Consultas médicas combinam termos exatos (nomes de fármacos, siglas como `HELLP`, valores como `150/95 mmHg`, semanas gestacionais `28ª`) com formulações semânticas em linguagem natural (ex.: relato da gestante). Além disso, embeddings gerados diretamente sobre células numéricas de tabelas perdem precisão semântica.

## Decisão

1. **Indexação multi-vetor / parent–child (`chunk.py` + `build_index.py`):**
   - Indexar `text_for_index` (título, seção, legenda, cabeçalhos e contexto descritivo) no **ChromaDB** (`BAAI/bge-m3` em CPU, configurável para `intfloat/multilingual-e5-base`) e no **BM25** em memória.
   - Armazenar o conteúdo completo (`content`: tabela Markdown íntegra ou Mermaid + passos do fluxograma + `image_paths`) no **MongoDB** (`rag_chunks`), retornando-o à LLM e à UI.
2. **Busca híbrida com Reciprocal Rank Fusion (`rag_service.py`):**
   - Combinar os rankings denso (ChromaDB) e lexical (BM25) via `score = sum(1 / (60 + rank_i))`, com suporte a `OptionalReranker` e limiar `RETRIEVAL_MIN_SCORE`.
3. **Guardrails e auditoria:**
   - Sem trecho acima do limiar → `"não encontrei orientação na base"`.
   - Citações no formato literal `"o protocolo X, p. Y, indica..."` com aviso de transcrição VLM revisada.
   - Registrar toda consulta em `rag_audit_logs`.

## Alternativas consideradas

- **Busca vetorial pura:** descartada por baixa precisão em termos exatos e doses.
- **BM25 puro:** descartado por falha com sinônimos e linguagem leiga nos relatos.

## Consequências

- **Positivas:** combina precisão lexical para fármacos/números com generalização semântica e rastreabilidade completa.
- **Negativas:** exige calibração do `RETRIEVAL_MIN_SCORE` na Fase F8 conforme a escala RRF/reranker.
