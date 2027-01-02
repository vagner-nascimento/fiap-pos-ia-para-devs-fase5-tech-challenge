# Architecture Decision Records (ADRs)

Registro consolidado das decisões arquiteturais estruturais tomadas para a **Guardiã AI** (Infraestrutura, RAG Multimodal e Dados/ML).

## Índice

| ID | Frente | Título | Data | Status | Arquivo |
|---|---|---|---|---|---|
| ADR-0001 | Infra / RAG | Bancos containerizados: ChromaDB dedicado + MongoDB 7 | 2026-12-14 | Aceito | [0001-bancos-containerizados-chromadb-e-mongodb.md](0001-bancos-containerizados-chromadb-e-mongodb.md) |
| ADR-0002 | Infra / RAG | Separação entre container `backend` enxuto e serviço `ingest` (`--profile ingest`) | 2026-12-14 | Aceito | [0002-separacao-backend-enxuto-e-servico-ingest-profile.md](0002-separacao-backend-enxuto-e-servico-ingest-profile.md) |
| ADR-0003 | Infra | Python 3.13 e gestão de dependências CPU via `uv` | 2026-12-14 | Aceito | [0003-python-3-13-e-dependencias-uv-cpu.md](0003-python-3-13-e-dependencias-uv-cpu.md) |
| ADR-0004 | RAG | Pipeline multimodal (Docling + PyMuPDF + VLM) e gate de revisão humana | 2026-12-14 | Aceito | [0004-pipeline-multimodal-docling-pymupdf-vlm-e-gate-revisao.md](0004-pipeline-multimodal-docling-pymupdf-vlm-e-gate-revisao.md) |
| ADR-0005 | RAG | Recuperação híbrida (RRF) e indexação parent–child | 2026-12-14 | Aceito | [0005-recuperacao-hibrida-rrf-e-indexacao-parent-child.md](0005-recuperacao-hibrida-rrf-e-indexacao-parent-child.md) |
| ADR-0006 | Infra / Backend | Arquitetura em camadas no `backend/src/` e contrato REST `/api/rag/*` | 2026-12-14 | Aceito | [0006-arquitetura-camadas-backend-e-contrato-rag.md](0006-arquitetura-camadas-backend-e-contrato-rag.md) |
| ADR-0007 | Dados / ML | Usar somente o dataset UCI no benchmark inicial *(ant. ADR-001)* | 2026-12-01 | Aceita para o benchmark exploratório | [0007-uci-como-benchmark-inicial.md](0007-uci-como-benchmark-inicial.md) |
| ADR-0008 | Dados / ML | Preparação conservadora e auditável do benchmark UCI *(ant. ADR-002)* | 2026-12-01 | Aceita; conversões de unidade pendentes de validação da fonte | [0008-preparacao-conservadora-do-benchmark-uci.md](0008-preparacao-conservadora-do-benchmark-uci.md) |
| ADR-0009 | Dados / ML | Protocolo de comparação Random Forest e XGBoost *(ant. ADR-003)* | 2026-12-01 | Aceita para experimentação exploratória | [0009-protocolo-de-comparacao-de-modelos.md](0009-protocolo-de-comparacao-de-modelos.md) |
| ADR-0010 | Dados / ML | Pipeline de ML offline e artefatos exploratórios *(ant. ADR-004)* | 2026-12-01 | Aceita; integração com serviços de produção não aprovada | [0010-pipeline-ml-e-artefatos-exploratorios.md](0010-pipeline-ml-e-artefatos-exploratorios.md) |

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
