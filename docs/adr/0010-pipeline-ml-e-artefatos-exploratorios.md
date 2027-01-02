# ADR-0010: Pipeline de ML e artefatos exploratórios

- **Status:** Aceita; integração com serviços de produção não aprovada
- **Data:** 2026-12-01
- **Referência anterior:** ADR-004 (frente Dados/ML)

## Contexto

O backend já possui responsabilidades de API e serviços, mas ainda não há uma service de inferência nem critérios de validação clínica ou operacional para um modelo. A exploração de dados e o treinamento precisam ser executáveis e auditáveis sem adicionar suas dependências pesadas ao runtime normal da API.

## Decisão

- Implementar profiling, preparação, EDA e treinamento como scripts offline em `backend/scripts/ml`.
- Declarar bibliotecas de análise e treinamento no extra opcional `ml`, separado das dependências base do backend.
- Gravar relatórios e gráficos em `backend/datasets/ml/reports/`, organizados por execução quando aplicável.
- Gravar o pipeline vencedor serializado com joblib e seus metadados em `backend/artifacts/ml/maternal-risk/<run_id>/`. Os metadados registram métricas, features e unidades, mapeamento de classes, versões de runtime, seed, hash dos dados e estado de aprovação.
- Marcar o artefato como exploratório e não integrá-lo a uma service de produção nem usá-lo em decisões clínicas sem revisão e validação adicionais.
- Tratar arquivos joblib como confiáveis apenas quando produzidos pelo pipeline controlado; não desserializar artefatos de origem desconhecida.

## Justificativa

A separação mantém a API leve e evita acoplar o ciclo de pesquisa ao ciclo de execução do serviço. Artefatos imutáveis por execução, relatórios e metadados facilitam rastrear de que dados e ambiente veio cada resultado. O aviso explícito reduz o risco de confundir um benchmark técnico com um modelo apto a uso clínico.

## Consequências e trade-offs

- O treinamento exige instalação explícita do extra `ml`; isso adiciona um passo ao ambiente de desenvolvimento, mas evita instalar bibliotecas de ML em todo runtime.
- A serialização com joblib permite salvar o pipeline completo, incluindo pré-processamento, mas depende de compatibilidade de versões e deve ser tratada como execução de código ao desserializar.
- O layout por `run_id` preserva histórico e evita sobrescrita acidental, ao custo de ocupar mais espaço.
- O artefato ainda não tem carregador, endpoint ou integração com service; adicioná-los exigirá contrato de inferência, validação do artefato, estratégia de distribuição e aprovação apropriada.
- Resultados exploratórios, inclusive explicações SHAP, não demonstram causalidade, ausência de viés ou validade clínica.

## Alternativas consideradas

- **Adicionar dependências de ML às dependências base do backend:** rejeitada para não aumentar o runtime da API sem uma funcionalidade de inferência aprovada.
- **Treinar durante a inicialização do servidor:** rejeitada por tornar a inicialização lenta, não determinística e acoplada à disponibilidade dos dados de pesquisa.
- **Carregar imediatamente o modelo em uma service:** rejeitada enquanto unidades, conflitos de rótulos e validade do benchmark não forem revisados.
