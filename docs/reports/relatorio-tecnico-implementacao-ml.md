# Relatório técnico — pipeline exploratório de ML para risco materno

- **Data do relatório:** 2026-12-01
- **Execução detalhada:** `20261201T231503529410Z` (23:15 UTC)
- **Status:** benchmark exploratório; não validado clinicamente e não integrado à API

## 1. Resumo executivo

Foi implementado um fluxo reprodutível para perfilar as fontes disponíveis, preparar um benchmark exclusivamente com o dataset Maternal Health Risk da UCI, gerar análises exploratórias e comparar Random Forest e XGBoost. A implementação não mistura automaticamente fontes com classes, atributos e unidades ainda não validados.

Dos **1.014 registros brutos da UCI**, a preparação manteve **381 registros não ambíguos**, reuniu repetições idênticas e colocou **215 registros** de **35 grupos com rótulos conflitantes** em quarentena. O benchmark final contém 204 registros de risco baixo, 76 de risco médio e 101 de risco alto.

Foram realizadas 30 tentativas aleatórias de hiperparâmetros para cada modelo, usando validação cruzada estratificada de cinco folds no treino. O **Random Forest foi selecionado pelo critério definido antes da avaliação: maior recall médio de alto risco na validação cruzada; em empate, macro-F1 e depois precisão de alto risco**. Ele alcançou recall de alto risco de 0,8625 na validação cruzada, contra 0,8000 do XGBoost.

No teste reservado de 77 registros, os dois modelos obtiveram recall de alto risco de 0,952. O XGBoost, porém, teve macro-F1, balanced accuracy e recall da classe média superiores. Portanto, “vencedor” significa apenas vencedor segundo o critério de seleção exploratório adotado — **não é uma conclusão de superioridade geral, validade clínica ou aptidão para produção**.

## 2. Escopo e componentes implementados

O fluxo executável foi dividido em scripts independentes no diretório `backend/scripts/ml`:

1. `00_profile_sources.py`: inventário dos CSVs, distribuição de alvos, valores ausentes, duplicatas e alertas.
2. `01_build_uci_benchmark.py`: preparação conservadora do benchmark UCI, conversões, deduplicação, quarentena de conflitos e manifesto.
3. `02_generate_eda.py`: gráficos e estatísticas do benchmark preparado.
4. `03_train_compare_models.py`: busca aleatória, validação, comparação de métricas, gráficos, explicações SHAP e persistência do candidato selecionado.

As dependências de análise e treinamento são oferecidas no extra opcional `ml`, sem serem acrescentadas às dependências básicas do backend. Os relatórios por execução são gravados em `backend/datasets/ml/reports/`; o pipeline serializado e seus metadados são salvos em `backend/artifacts/ml/maternal-risk/<run_id>/`.

O fluxo principal pode ser reproduzido a partir de `backend` com:

```powershell
uv sync --extra ml --extra dev
uv run --extra ml python scripts/ml/00_profile_sources.py
uv run --extra ml python scripts/ml/01_build_uci_benchmark.py
uv run --extra ml python scripts/ml/02_generate_eda.py
uv run --extra ml python scripts/ml/03_train_compare_models.py --n-iter 30 --cv-folds 5
```

O código e as regras arquiteturais relacionados estão descritos no [README do backend](../../backend/README.md), no [plano de implementação](../plans/plano-unificacao-eda-e-treinamento-ml.md) e nos [ADRs](../adrs/README.md).

## 3. Profiling das fontes e decisão de escopo

O profiling inventariou cinco CSVs, totalizando 10.289 linhas de origem. O relatório encontrou oito alertas, entre eles: duplicatas exatas, classes binárias ou alvo ausente em algumas fontes, possível coluna derivada do alvo (`RiskLevelencoded`) e campos que podem identificar pessoas (`Name`, `Patient ID`).

| Fonte | Linhas | Duplicatas exatas | Alertas |
| --- | ---: | ---: | ---: |
| CIDRS Maternal Health Risk Dataset A Three-Tier | 802 | 0 | 0 |
| Dataset related to maternal health pregnancy | 1.165 | 0 | 2 |
| Maternal Health Risk Assessment Dataset | 1.205 | 18 | 3 |
| Maternal Health Risk Data Set (UCI) | 1.014 | 562 | 1 |
| Mathernal_Risk | 6.103 | 0 | 2 |

A decisão foi **não concatenar essas fontes**. O benchmark e as métricas abaixo usam somente UCI. Os demais arquivos foram perfilados, mas suas semânticas e compatibilidade não foram confirmadas para treinamento conjunto.

### Distribuição das classes no benchmark

![Distribuição das classes do benchmark UCI](../../backend/datasets/ml/reports/eda/uci_benchmark/class_distribution.png)

| Classe | Registros | Participação |
| --- | ---: | ---: |
| Baixo (`low`) | 204 | 53,5% |
| Médio (`medium`) | 76 | 19,9% |
| Alto (`high`) | 101 | 26,5% |

O conjunto é desbalanceado, especialmente pela menor quantidade de exemplos da classe média. Isso torna insuficiente avaliar os modelos somente pela accuracy.

## 4. Preparação dos dados e qualidade

### 4.1 Esquema e transformações

O benchmark usa seis variáveis numéricas e o alvo `risk_level`:

| Variável | Unidade canônica |
| --- | --- |
| `age_years` | anos |
| `systolic_bp_mmhg` | mmHg |
| `diastolic_bp_mmhg` | mmHg |
| `blood_sugar_mg_dl` | mg/dL |
| `body_temp_c` | °C |
| `heart_rate_bpm` | batimentos por minuto |

O script aplica as seguintes conversões:

- `BS` é **assumida** como mmol/L e multiplicada por 18,0182 para obter mg/dL.
- `BodyTemp` é **assumida** como Fahrenheit e convertida para Celsius com `(valor - 32) × 5/9`.

**A confirmação dessas unidades na documentação da fonte continua pendente.** As fórmulas estão no manifesto, mas a documentação explícita não deve ser interpretada como prova de que a premissa de origem está correta. Essa incerteza limita a interpretação do modelo e deve ser resolvida antes de ampliar o benchmark ou considerar integração operacional.

### 4.2 Duplicatas, rótulos conflitantes e outliers

- Registros repetidos com os mesmos preditores e o mesmo alvo foram colapsados; suas linhas e contagens de origem foram preservadas.
- Quando um grupo de preditores idênticos continha alvos diferentes, **todo o grupo** foi excluído do benchmark de treino e salvo em `quarantined_conflicting_labels.csv`: 215 linhas em 35 grupos.
- Não houve valores ausentes nas seis features nem no alvo dos 381 registros preparados.
- O critério estatístico IQR gerou **80 sinalizações de feature/registro**: 19 para idade, 60 para glicemia convertida e uma para frequência cardíaca. Entre elas há frequência cardíaca igual a 7. Todas ficaram marcadas para revisão; nenhuma foi corrigida ou removida automaticamente. Uma sinalização estatística, isoladamente, não comprova erro de medição.

### 4.3 Gráficos exploratórios

![Distribuições das variáveis por classe](../../backend/datasets/ml/reports/eda/uci_benchmark/feature_distributions_by_class.png)

![Correlação entre variáveis](../../backend/datasets/ml/reports/eda/uci_benchmark/feature_correlations.png)

A maior correlação linear observada entre duas features foi entre pressão sistólica e diastólica (0,81). A glicemia também apresentou distribuição distinta entre classes no gráfico exploratório. Essas visualizações descrevem este conjunto e **não demonstram causalidade, validade clínica ou ausência de viés**.

## 5. Protocolo experimental

- **Variáveis:** as seis features do esquema canônico acima; três classes (`high`, `low`, `medium`).
- **Divisão:** 80% treino e 20% teste, estratificada e com `random_state=42`. O teste reservado contém 77 registros; os outros 304 compõem o treino da busca.
- **Validação cruzada:** cinco folds estratificados, comuns aos dois modelos e aplicados somente ao treino.
- **Busca:** `RandomizedSearchCV`, 30 combinações aleatórias por modelo. Foram pesquisadas configurações de árvores, profundidade, critérios de amostragem e regularização.
- **Critério de busca:** recall de alto risco; desempate por macro-F1 e depois precisão de alto risco.
- **Comparação final:** accuracy, balanced accuracy, macro-F1, weighted-F1, precisão/recall/F1 por classe e métricas específicas de alto risco.
- **Desbalanceamento:** sem reamostragem nesta execução. O peso de classes foi explorado no espaço do Random Forest; o componente XGBoost calcula pesos balanceados no `fit`, usando somente o alvo recebido naquele fold.
- **Pré-processamento:** pipeline inclui imputação mediana; não havia valores ausentes no benchmark desta execução.
- **Teste reservado:** usado para avaliação final, não para escolher os hiperparâmetros ou o vencedor.

## 6. Tentativas aleatórias e evolução da busca

O gráfico mostra o melhor recall médio de alto risco acumulado conforme as tentativas progridem. **Não representa a evolução da accuracy no teste nem o aprendizado de uma rede ao longo de épocas.**

![Evolução do melhor recall de validação cruzada na busca aleatória](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/search_convergence.png)

| Modelo | Tentativas | Melhor recall CV | Evolução do melhor resultado |
| --- | ---: | ---: | --- |
| Random Forest | 30 | 0,8625 | 0,8125 na tentativa 1; 0,8375 na 7; 0,8625 na 15; sem melhora até a 30 |
| XGBoost | 30 | 0,8000 | 0,8000 já na tentativa 1; sem melhora até a 30 |

A curva estabilizou durante esse orçamento. Isso **não prova** que a busca explorou todo o espaço ou que um método Bayesiano nunca ajudaria; indica apenas que os resultados desta execução não mostram melhora após as tentativas indicadas. A prioridade seguinte deve ser revisar dados e premissas, não aumentar automaticamente a complexidade do otimizador.

### Melhores configurações encontradas

| Random Forest | XGBoost |
| --- | --- |
| `n_estimators=700` | `n_estimators=800` |
| `max_depth=6` | `max_depth=4` |
| `min_samples_split=2` | `learning_rate≈0,0130` |
| `min_samples_leaf=4` | `min_child_weight=3` |
| `max_features=0,75` | `subsample=0,7`; `colsample_bytree=0,9` |
| `class_weight=None` | `gamma=1`; `reg_alpha=1`; `reg_lambda=1` |

Os CSVs contêm os parâmetros e métricas de cada tentativa, além dos resultados por fold:

- [30 tentativas do Random Forest](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/search_results_random_forest.csv)
- [30 tentativas do XGBoost](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/search_results_xgboost.csv)

## 7. Comparação dos modelos

### 7.1 Métricas do teste reservado

| Métrica | Random Forest | XGBoost | Melhor valor observado |
| --- | ---: | ---: | --- |
| Accuracy | **0,792** | 0,779 | Random Forest |
| Balanced accuracy | 0,721 | **0,769** | XGBoost |
| Macro-F1 | 0,724 | **0,757** | XGBoost |
| Weighted-F1 | 0,773 | **0,783** | XGBoost |
| Recall de alto risco | **0,952** | **0,952** | Empate |
| Precisão de alto risco | 0,870 | **0,909** | XGBoost |

![Comparação de métricas no teste reservado](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/model_comparison.png)

### 7.2 Métricas por classe no teste

| Classe | Modelo | Precisão | Recall | F1 | Suporte |
| --- | --- | ---: | ---: | ---: | ---: |
| Alto | Random Forest | 0,870 | 0,952 | 0,909 | 21 |
| Alto | XGBoost | 0,909 | 0,952 | 0,930 | 21 |
| Baixo | Random Forest | 0,783 | 0,878 | 0,828 | 41 |
| Baixo | XGBoost | 0,838 | 0,756 | 0,795 | 41 |
| Médio | Random Forest | 0,625 | 0,333 | 0,435 | 15 |
| Médio | XGBoost | 0,500 | 0,600 | 0,545 | 15 |

![Precisão, recall e F1 por classe](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/per_class_metrics.png)

As matrizes de confusão mostram de onde vêm as diferenças:

- **Random Forest:** classificou corretamente 20/21 casos altos, 36/41 baixos e 5/15 médios. Nove casos médios foram classificados como baixos.
- **XGBoost:** classificou corretamente 20/21 casos altos, 31/41 baixos e 9/15 médios. Oito casos baixos foram classificados como médios e seis médios como baixos.

![Matriz de confusão do Random Forest](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/confusion_matrix_random_forest.png)

![Matriz de confusão do XGBoost](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/confusion_matrix_xgboost.png)

### 7.3 Métricas da validação cruzada e seleção

| Métrica CV do melhor candidato de cada busca | Random Forest | XGBoost |
| --- | ---: | ---: |
| Recall alto — média ± desvio-padrão | **0,8625 ± 0,0729** | 0,8000 ± 0,0729 |
| Precisão alto — média ± desvio-padrão | 0,7839 ± 0,0686 | **0,8115 ± 0,0893** |
| Macro-F1 — média ± desvio-padrão | 0,6683 ± 0,0411 | **0,6799 ± 0,0469** |

**Vencedor pelo critério configurado: Random Forest.** Sua seleção decorre do maior recall médio de alto risco na validação cruzada. O XGBoost teve macro-F1 e precisão de alto risco CV ligeiramente melhores, além de balanced accuracy, macro-F1 e recall da classe média melhores no teste. Como o teste tem somente 15 exemplos médios e 21 altos, a diferença observada deve ser tratada com cautela; ela não sustenta uma afirmação estatística de superioridade.

## 8. Interpretabilidade exploratória

As explicações SHAP foram geradas para o candidato selecionado, com alvo explicativo de alto risco. A importância global média posicionou glicemia, pressão sistólica e temperatura entre as variáveis de maior contribuição para as saídas do modelo nesta amostra.

![Importância SHAP global para alto risco](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/shap_global_importance_high_risk.png)

![Distribuição de valores SHAP para alto risco](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/shap_summary_high_risk.png)

Um caso do teste reservado, identificado como alto risco e previsto como alto, recebeu probabilidade estimada de 0,736 para a classe `high`. O gráfico explica a saída desse exemplo específico:

![Explicação SHAP de um caso de alto risco](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/shap_case_high_risk.png)

SHAP descreve contribuições do modelo para uma predição; não identifica causas, não comprova validade clínica e não garante explicabilidade adequada para decisão individual.

## 9. Artefato, rastreabilidade e reprodutibilidade

O candidato salvo é um pipeline serializado por joblib:

- [Artefato `model.joblib`](../../backend/artifacts/ml/maternal-risk/20261201T231503529410Z/model.joblib)
- [Metadados da execução](../../backend/artifacts/ml/maternal-risk/20261201T231503529410Z/metadata.json)
- [Métricas detalhadas por modelo](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/metrics_by_model.csv)
- [Relatório de classificação completo](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/classification_report.json)
- [Manifesto da preparação UCI](../../backend/datasets/ml/processed/uci_benchmark/preparation_manifest.json)
- [Perfil e alertas das cinco fontes](../../backend/datasets/ml/reports/eda/source_profile.json)

O manifesto do artefato registra, entre outros itens, a execução, o modelo, o mapeamento de classes, as features/unidades, métricas, semente, versões de runtime e SHA-256 do CSV de treinamento. As versões registradas foram Python 3.13.12, NumPy 2.5.5, pandas 3.1.2, scikit-learn 1.9.1 e XGBoost 3.4.1.

O artefato foi marcado como `exploratory_not_clinically_validated`. Joblib usa serialização baseada em pickle; somente artefatos confiáveis e produzidos pelo pipeline controlado devem ser carregados. A API ainda não carrega esse modelo e nenhuma service de inferência foi implementada.

## 10. Limitações, riscos e próximos passos

1. **Validar unidades na fonte:** confirmar a unidade de `BS` e `BodyTemp`; corrigir a transformação e regenerar preparação, EDA e treinamento se necessário.
2. **Revisar as 215 linhas em quarentena:** entender os 35 grupos de features com rótulos conflitantes e documentar a origem das inconsistências. Não reintroduzi-los por maioria sem evidência.
3. **Investigar alertas IQR:** revisar especialmente frequência cardíaca igual a 7, sem assumir que toda sinalização seja erro.
4. **Validar a fonte e o alvo:** conferir as definições das três classes e o contexto de coleta. A distribuição e os rótulos de um dataset público não equivalem a validação clínica independente.
5. **Avaliar estabilidade:** usar mais de uma divisão/semente ou validação repetida e intervalos de incerteza, mantendo separação apropriada entre grupos caso sejam identificados.
6. **Tratar a classe média:** investigar por que seu recall é baixo no Random Forest; testar pesos e reamostragem apenas como experimentos controlados dentro dos folds de treino.
7. **Evitar otimização prematura:** as curvas de busca não mostram progresso depois das tentativas 15 (Random Forest) e 1 (XGBoost), mas a qualidade dos dados e o protocolo são prioridades antes de adicionar Optuna/TPE.
8. **Só então avaliar outras fontes:** harmonizar definições, unidades, classes, identificadores e proveniência; testar robustez por fonte antes de qualquer fusão.
9. **Não usar em produção ou decisão clínica nesta etapa:** são necessários validação externa, revisão das premissas, avaliação de segurança e viés, contrato de inferência e aprovação apropriada.

## 11. Arquivos de saída da execução

Todos os artefatos da execução detalhada podem ser consultados diretamente:

- [Relatórios e gráficos da avaliação](../../backend/datasets/ml/reports/model_evaluation/20261201T231503529410Z/)
- [EDA do benchmark](../../backend/datasets/ml/reports/eda/uci_benchmark/)
- [Dados preparados, manifesto e quarentena](../../backend/datasets/ml/processed/uci_benchmark/)
- [Artefato e metadados do candidato](../../backend/artifacts/ml/maternal-risk/20261201T231503529410Z/)

O resultado desta etapa é uma **linha de base técnica auditável**, não um modelo pronto para uso clínico ou operacional.

