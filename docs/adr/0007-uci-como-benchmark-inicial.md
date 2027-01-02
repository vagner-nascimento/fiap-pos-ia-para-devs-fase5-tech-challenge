# ADR-0007: UCI como benchmark inicial

- **Status:** Aceita para o benchmark exploratório
- **Data:** 2026-12-01
- **Referência anterior:** ADR-001 (frente Dados/ML)

## Contexto

O projeto possui diversas fontes de dados relacionadas a risco materno. Elas diferem em colunas, definições de variáveis, unidades e taxonomias de alvo. Algumas contêm somente classes binárias, rótulos ausentes ou campos derivados do próprio alvo. Concatená-las sem validar essas diferenças pode introduzir incompatibilidade semântica, vazamento e viés de origem.

## Decisão

O primeiro benchmark supervisionado utiliza exclusivamente o dataset **Maternal Health Risk** da UCI. As outras fontes podem ser perfiladas para auditoria, mas não são unificadas nem usadas no treinamento até que classes, medidas, unidades e compatibilidade sejam verificadas.

## Justificativa

Restringir o escopo permite estabelecer um fluxo de preparação e comparação reproduzível sem presumir que colunas de nomes semelhantes representam a mesma medida ou que rótulos de diferentes fontes sejam equivalentes.

## Consequências e trade-offs

- O benchmark inicial tem menos dados e sua representatividade fica limitada a uma única fonte.
- As métricas não medem generalização entre fontes ou populações.
- A decisão evita misturar dados incompatíveis, mas posterga qualquer benefício potencial de aumentar o volume com outras fontes.
- A inclusão de outra fonte exige uma decisão explícita sobre esquema, definições, unidades e classes, além de uma avaliação de mudança de domínio.

## Alternativas consideradas

- **Concatenar imediatamente todos os CSVs:** rejeitada por não haver compatibilidade de variáveis e rótulos estabelecida.
- **Unificar apenas por nomes de colunas parecidos:** rejeitada porque semelhança nominal não demonstra equivalência de medida, população ou unidade.
