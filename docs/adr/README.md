# Architecture Decision Records (ADRs)

Registro das decisões arquiteturais estruturais tomadas para a camada de ingestão de PDFs e RAG multimodal da **Guardiã AI**.

## Índice

| ID | Título | Status | Arquivo |
|---|---|---|---|
| ADR-0001 | Bancos containerizados: ChromaDB dedicado + MongoDB 7 | Aceito | [0001-bancos-containerizados-chromadb-e-mongodb.md](0001-bancos-containerizados-chromadb-e-mongodb.md) |
| ADR-0002 | Separação entre container `backend` enxuto e serviço `ingest` (`--profile ingest`) | Aceito | [0002-separacao-backend-enxuto-e-servico-ingest-profile.md](0002-separacao-backend-enxuto-e-servico-ingest-profile.md) |
| ADR-0003 | Python 3.13 e gestão de dependências CPU via `uv` | Aceito | [0003-python-3-13-e-dependencias-uv-cpu.md](0003-python-3-13-e-dependencias-uv-cpu.md) |
| ADR-0004 | Pipeline multimodal (Docling + PyMuPDF + VLM) e gate de revisão humana | Aceito | [0004-pipeline-multimodal-docling-pymupdf-vlm-e-gate-revisao.md](0004-pipeline-multimodal-docling-pymupdf-vlm-e-gate-revisao.md) |
| ADR-0005 | Recuperação híbrida (RRF) e indexação parent–child | Aceito | [0005-recuperacao-hibrida-rrf-e-indexacao-parent-child.md](0005-recuperacao-hibrida-rrf-e-indexacao-parent-child.md) |
| ADR-0006 | Arquitetura em camadas no `backend/src/` e contrato REST `/api/rag/*` | Aceito | [0006-arquitetura-camadas-backend-e-contrato-rag.md](0006-arquitetura-camadas-backend-e-contrato-rag.md) |

---

## Template para novos ADRs

```markdown
# ADR-XXXX: Título curto da decisão

- **Status:** Proposto | Aceito | Substituído por ADR-YYYY
- **Data:** YYYY-MM-DD

## Contexto
Descrição objetiva do problema e das restrições técnicas ou de negócio.

## Decisão
O que foi escolhido e por quê.

## Alternativas consideradas
Opções avaliadas e motivo do descarte.

## Consequências
Impactos positivos, negativos e trade-offs operacionais.
```
