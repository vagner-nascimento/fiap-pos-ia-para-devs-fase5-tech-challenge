# Architecture Decision Records

Este diretório registra decisões arquiteturais relevantes do projeto. Cada ADR descreve o contexto, a decisão adotada, suas justificativas, consequências e alternativas consideradas.

## Decisões

| ADR | Decisão | Status |
| --- | --- | --- |
| [ADR-001](./adr-001-uci-como-benchmark-inicial.md) | Usar somente o dataset UCI no benchmark inicial | Aceita para o benchmark exploratório |
| [ADR-002](./adr-002-preparacao-conservadora-do-benchmark-uci.md) | Preparar os dados de forma auditável, preservando conflitos e outliers para revisão | Aceita; conversões de unidade pendentes de validação da fonte |
| [ADR-003](./adr-003-protocolo-de-comparacao-de-modelos.md) | Comparar Random Forest e XGBoost com busca aleatória e critério prioritário de recall de alto risco | Aceita para experimentação exploratória |
| [ADR-004](./adr-004-pipeline-ml-e-artefatos-exploratorios.md) | Manter o pipeline de ML em scripts offline, com dependências opcionais e artefatos versionados por execução | Aceita; sem integração de produção |

