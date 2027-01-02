# ADR-0009: Protocolo de comparação de modelos

- **Status:** Aceita para experimentação exploratória
- **Data:** 2026-12-01
- **Referência anterior:** ADR-003 (frente Dados/ML)

## Contexto

O benchmark preparado tem poucas centenas de exemplos e distribuição desigual entre as classes. A comparação deve considerar o custo de deixar de identificar a classe de alto risco, sem ignorar o desempenho nas outras classes. A busca de hiperparâmetros também deve manter o conjunto de teste fora da otimização.

## Decisão

Comparar **Random Forest** e **XGBoost** sob o mesmo protocolo:

- Dividir os dados em treino e teste estratificados (80/20), usando semente fixa.
- Ajustar hiperparâmetros somente no treino por `RandomizedSearchCV`, com 30 tentativas por modelo e os mesmos folds de validação cruzada estratificada (5 folds na execução atual).
- Priorizar recall da classe `high` para selecionar configurações; usar macro-F1 e precision de `high` como critérios complementares e de desempate.
- Comparar e reportar accuracy, balanced accuracy, F1, precision, recall e métricas por classe no conjunto de teste reservado.
- Escolher o modelo final pela média de recall de `high` na validação cruzada; em empate, usar macro-F1 e depois precision de `high`.
- Depois da avaliação, ajustar o pipeline vencedor em todos os registros disponíveis para gerar o artefato experimental.
- Não iniciar busca Bayesiana ou algoritmo genético sem evidência de que o orçamento aleatório inicial é insuficiente e de que uma busca adicional se justifica.

## Justificativa

Recall de alto risco foi definido como prioridade exploratória para reduzir falsos negativos nessa classe. A macro-F1 fornece uma visão que dá peso semelhante às classes, e a precision de alto risco ajuda a expor o custo de classificar muitos registros como alto risco. A divisão estratificada e os folds comuns facilitam uma comparação mais justa em um conjunto pequeno.

## Consequências e trade-offs

- A prioridade por recall pode aceitar mais falsos positivos e não constitui um limiar clínico ou uma política de decisão.
- A busca aleatória limita o custo e a complexidade; pode não encontrar a melhor configuração do espaço de parâmetros.
- Cinco folds e uma única divisão de teste fornecem evidência limitada e sensível à amostra; não substituem validação externa.
- A comparação produz métricas por modelo e classe, evitando resumir o resultado a uma única accuracy, mas métricas de uma amostra pequena têm incerteza relevante.
- Reajustar o vencedor em todos os dados aproveita o conjunto disponível no artefato; a avaliação de teste permanece registrada como estimativa do protocolo, não como validação independente do modelo reajustado.
- Optuna/TPE e algoritmos genéticos permanecem alternativas futuras condicionadas a evidências; nenhum foi adotado nesta implementação.

## Alternativas consideradas

- **Selecionar por accuracy:** rejeitada como critério único por poder mascarar desempenho fraco em classes minoritárias.
- **Usar busca exaustiva ampla ou algoritmo genético desde o início:** rejeitada por custo e complexidade sem evidência de benefício neste estágio.
- **Aplicar reamostragem automaticamente:** rejeitada; o baseline começa sem reamostragem. Pesos de classe e técnicas de reamostragem devem ser experimentos separados e restritos aos folds de treino.
