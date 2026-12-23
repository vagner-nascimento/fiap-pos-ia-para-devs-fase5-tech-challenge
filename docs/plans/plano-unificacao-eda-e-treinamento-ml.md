# Plano de unificação, análise exploratória e treinamento dos modelos de ML

## Objetivo e escopo

Definir um fluxo reproduzível para auditar os CSVs disponíveis, construir um dataset unificado com rótulos e variáveis comparáveis, produzir análises exploratórias voltadas a desbalanceamentos e vieses, comparar Random Forest e XGBoost e armazenar o artefato selecionado no backend para carregamento posterior por uma service.

Este documento é um plano; não cria scripts, dependências ou artefatos de modelo. O alvo funcional descrito no PRD é a classificação de risco materno em baixo, médio e alto risco. O modelo deve ser tratado como apoio à decisão, sem alegação de validade clínica.

O benchmark inicial aprovado usa somente o dataset da UCI. Os demais CSVs permanecem no profiling até que suas definições de classes, variáveis e unidades sejam verificadas; não serão concatenados automaticamente.

## Situação observada nos arquivos atuais

Os CSVs estão em `backend/datasets/ml/raw/` e têm esquemas e distribuições diferentes. Um primeiro inventário local encontrou:

| Arquivo | Linhas | Alvo aparente | Contagens aparentes |
| --- | ---: | --- | --- |
| `CIDRS Maternal Health Risk Dataset A Three-Tier.csv` | 802 | `RiskLevel` | Low Risk: 124; Mid Risk: 503; High Risk: 175 |
| `Dataset related  to maternal health pregnancy.csv` | 1.165 | `Risk Level` | Low: 694; High: 471 |
| `Maternal Health Risk Assessment Dataset.csv` | 1.205 | `Risk Level` | Low: 713; High: 474; alvo ausente: 18 |
| `Maternal Health Risk Data Set.csv` | 1.014 | `RiskLevel` | low risk: 406; mid risk: 336; high risk: 272 |
| `Mathernal_Risk.csv` | 6.103 | `Status` | low risk: 2.001; mid risk: 2.043; high risk: 2.059 |

Esses números são um diagnóstico inicial, não uma decisão de inclusão. Devem ser recalculados pelo script de profiling e conferidos com a documentação e a origem de cada arquivo. Em particular, não se deve presumir que datasets com nomes de classes parecidos tenham a mesma definição clínica ou que linhas de arquivos diferentes sejam observações independentes.

Há diferenças importantes a resolver antes de concatenar: nomes de colunas, variáveis disponíveis, unidades e medidas de glicemia distintas, rótulos binários em alguns arquivos, alvo ausente e campos identificadores ou derivados, como `Name`, `Patient ID` e `RiskLevelencoded`.

## Estrutura sugerida

```text
backend/
├── scripts/
│   └── ml/
│       ├── 00_profile_sources.py
│       ├── 01_build_uci_benchmark.py
│       ├── 02_generate_eda.py
│       └── 03_train_compare_models.py
├── datasets/
│   └── ml/
│       ├── raw/                         # fontes originais, sem sobrescrita
│       ├── processed/                   # dataset normalizado e manifesto
│       └── reports/
│           ├── eda/                     # gráficos e tabelas da análise
│           └── model_evaluation/<run_id>/ # relatórios e comparação dos modelos
└── artifacts/
    └── ml/
        └── maternal-risk/<versao>/       # pipeline treinado e metadados
```

Os scripts de preparação e treinamento ficam fora de `src/`: são tarefas de análise/treinamento, não rotas ou lógica de serviço. A futura service deve apenas carregar o pipeline aprovado e executar inferência. Os testes devem permanecer diretamente em `backend/tests`, conforme a convenção do projeto.

## Etapas de trabalho

### 1. Inventariar e validar as fontes

Implementar `00_profile_sources.py` para ler todos os CSVs declarados, detectar encoding e delimitador quando necessário, e produzir um relatório por fonte com:

- dimensões, nomes de colunas, tipos inferidos, valores ausentes e valores únicos;
- frequências dos alvos, incluindo rótulos vazios, grafias e variações de caixa/espaços;
- duplicatas exatas, linhas potencialmente repetidas e conflitos de rótulo;
- domínios, faixas, unidades declaradas e estatísticas descritivas das variáveis numéricas;
- presença de identificadores, colunas derivadas do alvo e campos que não estarão disponíveis na entrada da aplicação;
- hash SHA-256 do arquivo e referência à fonte/versão já listada em `backend/datasets/REAME.md`.

Revisar a documentação de origem antes de aceitar mapeamentos. Registrar quais arquivos entram, quais ficam de fora e por quê. Não inferir unidades ou significado clínico somente pelo nome da coluna.

### 2. Definir o esquema canônico e construir o dataset

Implementar `01_build_unified_dataset.py` com mapeamentos explícitos por fonte e um dicionário de dados versionado. A primeira decisão é o conjunto de variáveis comparáveis e utilizáveis na aplicação. O PRD prevê idade, pressão sistólica e diastólica, glicemia, temperatura e frequência cardíaca; variáveis adicionais, como BMI ou semanas gestacionais, só podem ser usadas se sua definição, unidade e disponibilidade na inferência forem confirmadas.

Regras de preparação:

1. Padronizar nomes, tipos e rótulos por mapeamentos explícitos e testáveis.
2. Converter unidades somente quando a unidade de origem estiver confirmada, guardar a unidade canônica no dicionário e documentar a fórmula. Não tratar como equivalentes medições distintas de glicemia (por exemplo, BS, HbA1c e glicemia de jejum) sem comprovação de equivalência.
3. Mapear rótulos para uma taxonomia única (`low`, `medium`, `high`) apenas quando as fontes definirem classes compatíveis. Não criar classe média artificial em fontes binárias nem inferir rótulo por faixas de atributos.
4. Isolar registros sem alvo do treinamento supervisionado e contabilizá-los no relatório. Não descartá-los silenciosamente.
5. Remover `Name`, `Patient ID`, índices e quaisquer atributos que identifiquem registros ou codifiquem direta/indiretamente o alvo, como `RiskLevelencoded`. Preservar somente metadados técnicos de proveniência necessários à auditoria.
6. Investigar duplicatas dentro e entre fontes. Não remover registros conflitantes automaticamente; documentar e resolver ou excluir do conjunto de treino com justificativa. Garantir que duplicatas e grupos relacionados não atravessem treino, validação e teste.
7. Exportar o conjunto processado e um manifesto com fontes incluídas, hashes, regras de transformação, exclusões, contagens antes/depois, esquema e versão.

Se não houver um subconjunto de fontes com definições comparáveis para todas as classes, interromper a unificação e rever o escopo do dataset. Um conjunto menor, coerente e auditável é preferível a concatenar dados incompatíveis.

### 3. Gerar análises exploratórias e gráficos

Implementar `02_generate_eda.py` para operar sobre os dados processados e gerar imagens/tabelas em `backend/datasets/ml/reports/eda/`. O relatório deve permitir comparar fontes e não apenas mostrar estatísticas agregadas:

- volume de registros e distribuição absoluta/percentual de classes por fonte e no conjunto final;
- gráfico de barras empilhadas de classes por fonte, destacando fontes binárias, rótulos desconhecidos e desbalanceamentos;
- mapa de valores ausentes por variável e fonte;
- histogramas e boxplots/violin plots das variáveis numéricas, no geral e separados por classe/fonte;
- matriz de correlação das variáveis numéricas, com cautela para correlações induzidas por fonte;
- duplicatas exatas e potenciais, inconsistências de unidade, valores fora de domínio e conflitos entre atributos e alvo;
- distribuições por faixas etárias clinicamente justificadas e por outros subgrupos pertinentes que tenham suporte amostral suficiente;
- comparação das distribuições dos preditores e das classes entre fontes, para identificar mudança de domínio e possíveis efeitos de proveniência.

Outliers devem ser sinalizados e revisados, não removidos automaticamente. Relatar tamanho de amostra por subgrupo junto às métricas; evitar conclusões de viés baseadas em grupos muito pequenos. Correlação ou associação não deve ser apresentada como causalidade.

### 4. Definir protocolo de validação antes de treinar

Antes de comparar modelos, fixar e registrar uma semente, uma divisão de dados comum aos dois modelos e os critérios de seleção. A divisão deve ser estratificada pela classe; sempre que houver identificadores ou grupos de duplicatas, usar divisão agrupada para impedir vazamento entre partições. Se as fontes forem suficientemente independentes e compatíveis, acrescentar uma avaliação por fonte (treinar em algumas fontes e avaliar em outra) como teste de robustez, sem substituir a avaliação principal.

Manter um conjunto de teste final intocado durante seleção e ajuste de hiperparâmetros. Usar validação cruzada estratificada ou agrupada somente no treino. Se o tamanho ou a distribuição dos dados tornar a divisão inviável, documentar a limitação e preferir validação cruzada repetida com intervalos de incerteza, sem apresentar uma métrica pontual como garantia.

### 5. Treinar e comparar Random Forest e XGBoost

Implementar `03_train_compare_models.py`. Os dois candidatos devem receber as mesmas variáveis, partições e regras de validação, dentro de pipelines reprodutíveis. Hiperparâmetros são ajustados somente nas partições de treino:

1. Registrar primeiro um resultado de referência com parâmetros padrão e uma semente fixa.
2. Fazer uma busca aleatória inicial com `RandomizedSearchCV` em uma validação cruzada estratificada/agrupada de 3 a 5 folds, usando exatamente os mesmos folds para os dois modelos. Explorar inicialmente algumas dezenas de combinações por modelo; ampliar a busca somente se os melhores resultados ainda estiverem melhorando e o custo for aceitável.
3. Usar recall de alto risco como pontuação principal da busca, com macro-F1 e precision de alto risco como critérios de comparação e proteção contra um classificador que marque quase tudo como alto risco. Guardar as métricas completas de cada combinação, não apenas a pontuação usada para seleção.
4. Fixar os folds, o espaço de busca, a semente e as regras de desempate antes da execução. A busca e qualquer escolha de limiar ocorrem somente no conjunto de treino; o teste final não participa da otimização.

Espaços iniciais, a ajustar após validar o tamanho dos dados e o custo de treino:

- **Random Forest:** `n_estimators` (por exemplo, 200–1.000), `max_depth` (incluindo `None` e valores moderados), `min_samples_split`, `min_samples_leaf`, `max_features` e `class_weight` (`None`, `balanced` ou `balanced_subsample`).
- **XGBoost:** `n_estimators`, `max_depth`, `learning_rate` (busca em escala logarítmica), `min_child_weight`, `subsample`, `colsample_bytree`, `gamma`, `reg_alpha` e `reg_lambda`. Usar objetivo multiclasse coerente com as classes aprovadas e pesos por amostra calculados somente no treino.

Uma busca Bayesiana com Optuna/TPE pode ser uma segunda etapa se a busca aleatória mostrar que o espaço é promissor, mas exigir muitas avaliações. Um algoritmo genético é possível, porém não é a primeira escolha: aumenta a complexidade e o custo, não garante resultado melhor e pode sobreajustar a validação tanto quanto outras buscas. Considerá-lo apenas se houver evidência de que o espaço de busca é grande, misto/condicional e que métodos mais simples não estão explorando bem. Não fazer busca exaustiva em grades amplas.

#### Critério para decidir se vale iniciar busca Bayesiana

Tratar a decisão como uma etapa de validação, não como uma suposição de que outro otimizador será melhor:

1. Registrar para cada tentativa o recall de alto risco, macro-F1, precision de alto risco, dispersão entre folds e tempo de execução; gerar um gráfico de melhor resultado acumulado por número de tentativas.
2. Encerrar a busca aleatória quando o orçamento inicial definido antes do experimento terminar. Como regra operacional inicial, usar algumas dezenas de tentativas por modelo; observar especialmente a evolução na parte final da busca, sem usar o teste final para decidir.
3. Considerar Optuna/TPE somente se a curva ainda estiver melhorando de forma consistente ou houver grande variação entre as melhores configurações, e se a possível melhora justificar o custo adicional. Como sinal inicial de melhora material, pode-se testar ganho de pelo menos 1 ponto percentual absoluto no recall de alto risco ou macro-F1, desde que apareça em vários folds e não venha de uma queda inaceitável em outra métrica. Confirmar esse limiar antes de executar a busca.
4. Se a curva estabilizar, as diferenças forem menores que a incerteza entre folds ou a melhora ocorrer em apenas um fold, não adicionar outro otimizador. Se o resultado continuar ruim apesar da estabilidade, revisar qualidade/compatibilidade dos dados, atributos, rótulos e protocolo em vez de ampliar a busca automaticamente.
5. Se Optuna for usado, comparar com a busca aleatória sob o mesmo orçamento de avaliações, mesmos folds e mesmos critérios. Fazer a comparação dentro do treino (idealmente com validação aninhada ou uma partição de validação reservada); manter o teste final intocado até a avaliação final do modelo escolhido.

Começar sem reamostragem. Se a EDA demonstrar desbalanceamento relevante, testar pesos de classe e, como experimento separado, reamostragem aplicada apenas dentro de cada fold de treino. Nunca reamostrar antes da divisão ou no conjunto de teste. SMOTE não deve ser aplicado automaticamente: avaliar se os exemplos sintéticos são plausíveis para essas variáveis clínicas e documentar a decisão.

### 6. Avaliar desempenho, desbalanceamento e vieses

Implementar a etapa de avaliação em `03_train_compare_models.py` para avaliar ambos os modelos no mesmo teste final e produzir:

- matriz de confusão com contagens e proporções;
- relatório de classificação com precision, recall e F1 por classe, macro-F1, weighted-F1, balanced accuracy e acurácia (accuracy) como métrica secundária;
- recall da classe de alto risco como métrica primária, além de precision de alto risco e análise de falsos negativos/falsos positivos;
- curvas precision-recall e ROC one-vs-rest quando apropriadas, e calibração das probabilidades se forem exibidas ao usuário;
- métricas de desempenho por fonte e por subgrupos pertinentes (por exemplo, faixas etárias), com denominadores e intervalos de confiança;
- comparação entre desempenho em validação cruzada e teste, para identificar instabilidade e sobreajuste.

Salvar gráficos e tabelas da avaliação em `backend/datasets/ml/reports/model_evaluation/<run_id>/`, sem sobrescrever execuções anteriores. Incluir pelo menos:

- `model_comparison.png`: gráfico de barras agrupadas comparando Random Forest e XGBoost em accuracy, balanced accuracy, macro-F1, weighted-F1, recall e precision da classe de alto risco;
- `per_class_metrics.png`: comparação de precision, recall e F1 para cada classe, indicando a quantidade de exemplos de suporte;
- `confusion_matrix_<model>.png`: matrizes de confusão para cada modelo, com contagens e versão normalizada para facilitar comparar erros por classe;
- `high_risk_precision_recall.png`: curvas precision-recall da classe de alto risco, quando as probabilidades e o tamanho da amostra permitirem;
- `metrics_by_source_or_group.png`: comparação por fonte ou subgrupo, somente quando houver amostras suficientes para uma leitura responsável.

Gerar também `classification_report.json` e `metrics_by_model.csv` com os valores usados nos gráficos, suporte por classe, partição avaliada e versão do modelo. Quando houver validação cruzada repetida, mostrar variabilidade (por exemplo, barras de erro com desvio-padrão ou intervalo de confiança), sem misturar métricas de folds com as do teste final. Usar a mesma escala e conjunto de teste nos gráficos comparativos. Accuracy deve aparecer para contexto, mas não ser o critério de escolha isolado; destacar visualmente recall de alto risco e seus falsos negativos.

O PRD cita recall de alto risco de 0,85 como hipótese de meta, não como promessa. Confirmar previamente com o grupo se haverá piso de aceitação. Selecionar pelo recall de alto risco sujeito aos demais critérios acordados (macro-F1, precision de alto risco, estabilidade e calibração); não ajustar limiar usando o teste. Se nenhum modelo cumprir o critério mínimo ou os resultados forem instáveis, reportar que não há vencedor aprovado em vez de escolher o “menos ruim” como pronto para uso.

Descrever limitações de representatividade e generalização. Em particular, validar a população, o processo de rotulagem e a independência das fontes; não interpretar métricas em dados públicos como validação clínica para a população brasileira. O modelo prevê os rótulos disponíveis nos datasets, que podem não corresponder a desfechos clínicos observados.

### 7. Selecionar e empacotar o artefato

Salvar o pipeline completo selecionado — pré-processamento e estimador juntos — em `backend/artifacts/ml/maternal-risk/<versao>/`. O formato padrão proposto é `joblib`, acompanhado de `metadata.json` com:

- algoritmo e hiperparâmetros;
- versão do artefato, data de treinamento, seed e versões de Python, scikit-learn e XGBoost;
- ordem, nomes, significado e unidades das features; classes e mapeamentos;
- hashes das fontes e versão do manifesto de preparação;
- protocolo de validação, métricas finais e critério de seleção;
- eventuais limiares e calibração aprovados.

Treinar novamente o pipeline vencedor com os dados de treino/validação previstos no protocolo, sem incluir o teste final, e executar uma verificação de carregamento e predição antes de publicar o artefato. Carregar somente artefatos confiáveis produzidos pelo próprio pipeline; `joblib` usa serialização baseada em pickle e não deve ser usado para arquivos de origem desconhecida. Garantir que o artefato e suas dependências estejam disponíveis no build/runtime do backend quando a integração à service for implementada.

## Pacotes sugeridos

Adicionar dependências de ML como extra opcional no `backend/pyproject.toml`, separado das dependências necessárias para iniciar a API, por exemplo, um extra `ml`. Assim, o ambiente de treinamento pode instalá-las sem obrigar a API de produção a carregar ferramentas de EDA.

| Pacote | Uso |
| --- | --- |
| `pandas`, `numpy` | Leitura, validação, transformação e análise tabular |
| `scikit-learn` | Pipelines, divisão/validação, Random Forest, métricas e busca de hiperparâmetros |
| `xgboost` | Classificador XGBoost |
| `matplotlib`, `seaborn` | Gráficos estáticos de EDA e avaliação |
| `joblib` | Persistência do pipeline aprovado |
| `pytest` | Testes de preparação, validação e carregamento do artefato |
| `shap` | Explicabilidade global e por predição, conforme requisito do PRD |
| `imbalanced-learn` | Opcional; somente se for avaliada reamostragem dentro do pipeline de validação |
| `fairlearn` | Opcional; métricas de desempenho por grupos, quando a definição de grupos e o tamanho amostral permitirem |
| `optuna` | Opcional; busca Bayesiana TPE se a busca aleatória inicial justificar mais otimização |

Fixar intervalos/versões compatíveis no ambiente de treinamento e registrar as versões efetivamente usadas no manifesto e nos metadados do modelo. `shap`, `imbalanced-learn` e `fairlearn` podem permanecer opcionais até haver uma necessidade validada.

## Testes e critérios de conclusão

Criar testes em `backend/tests` para cobrir, no mínimo:

- leitura das variações conhecidas de colunas e rótulos;
- conversões de unidade documentadas e rejeição de valores/formas não reconhecidos;
- tratamento explícito de rótulos ausentes, classes incompatíveis e campos identificadores/leakage;
- detecção e tratamento de duplicatas, inclusive garantindo que grupos não vazem entre partições;
- reprodutibilidade do dataset preparado e da divisão;
- execução dos dois modelos com o mesmo esquema e cálculo correto das métricas por classe;
- round-trip do artefato (salvar, carregar e predizer com classes/probabilidades esperadas).

O trabalho está concluído quando os dados unificados têm proveniência e dicionário verificáveis; os relatórios mostram classes, ausências, duplicatas e diferenças por fonte; os dois modelos foram avaliados com protocolo comum e teste intocado; a decisão de vencedor (ou ausência de vencedor) está documentada; e o pipeline aprovado, com metadados suficientes para auditoria e carregamento posterior, está persistido no backend.
