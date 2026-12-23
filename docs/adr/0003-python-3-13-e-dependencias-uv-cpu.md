# ADR-0003: Python 3.13 e gestão de dependências CPU via `uv`

- **Status:** Aceito
- **Data:** 2026-12-14

## Contexto

O repositório original utilizava `python:3.11-slim` no `backend/Dockerfile`, enquanto o PRD v0.1 sugeria Python 3.12 com `requirements.txt`. Avaliou-se a atualização para Python 3.13 ou Python 3.15 (lançado em outubro de 2026).

## Decisão

Adotar **Python 3.13** (`python:3.13-slim` e `requires-python = ">=3.13"`) em `backend/pyproject.toml` + `backend/uv.lock`, com índice explícito de PyTorch CPU (`https://download.pytorch.org/whl/cpu`) em `[tool.uv.sources]`.

## Alternativas consideradas

- **Python 3.12:** viável, porém Python 3.13 traz suporte ativo mais longo e desempenho superior mantendo 100% de compatibilidade.
- **Python 3.15:** descartado neste momento devido à ausência de wheels binários maduros de `onnxruntime` para `cp315` no PyPI, o que impacta `docling` e o ecossistema local de embeddings.
- **`requirements.txt` avulso:** substituído pelo padrão oficial do repositório (`pyproject.toml` + `uv.lock`).

## Consequências

- **Positivas:** resolução verificada sem pacotes CUDA/NVIDIA no `uv.lock`; builds reproduzíveis e compatíveis com `docling 2.159+`, `pymupdf 2.2`, `chromadb-client 1.5.9` e `torch+cpu`.
- **Negativas:** exige reconstrução da imagem Docker ao atualizar de 3.11 para 3.13.
