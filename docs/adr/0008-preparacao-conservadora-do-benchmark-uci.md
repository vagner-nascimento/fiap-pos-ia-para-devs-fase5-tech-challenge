# ADR-0008: Preparação conservadora do benchmark UCI

- **Status:** Aceita; conversões de unidade pendentes de validação da fonte
- **Data:** 2026-12-01
- **Referência anterior:** ADR-002 (frente Dados/ML)

## Contexto

O CSV UCI contém registros repetidos e grupos com valores idênticos nos preditores, mas rótulos diferentes. Também há colunas com unidades que precisam ser convertidas para o esquema de trabalho. Correções ou exclusões automáticas podem apagar evidência de problemas na origem e distorcer a distribuição dos dados.

## Decisão

Preparar um benchmark canônico, rastreável e separado dos dados brutos:

- Utilizar seis preditores: idade, pressão sistólica, pressão diastólica, glicemia, temperatura corporal e frequência cardíaca; o alvo é `risk_level` com classes `low`, `medium` e `high`.
- Colapsar registros com preditores e rótulo idênticos, mantendo a contagem e as linhas de origem.
- Colocar em quarentena todos os registros de um grupo de preditores idênticos quando os rótulos forem conflitantes; não escolher um rótulo arbitrariamente.
- Registrar valores sinalizados pelo critério IQR para revisão, sem removê-los ou corrigi-los automaticamente.
- Registrar hashes da fonte, contagens, transformações, distribuição de classes e política de preparação em um manifesto.
- Converter `BS` assumindo mmol/L para mg/dL e `BodyTemp` assumindo Fahrenheit para Celsius, registrando as fórmulas e as premissas no manifesto. Essas unidades ainda precisam ser confirmadas na documentação da fonte; o resultado permanece exploratório enquanto essa revisão estiver pendente.

## Justificativa

As regras preservam proveniência e tornam explícitas decisões que poderiam alterar o conjunto de treino. A quarentena evita transformar inconsistência de rótulo em dado de referência, enquanto a revisão manual de outliers evita excluir automaticamente observações que podem ser legítimas.

## Consequências e trade-offs

- Reduzir duplicatas evita que registros repetidos dominem a avaliação, mas também reduz o tamanho efetivo do conjunto.
- Quarentenar conflitos diminui o número de exemplos treináveis e pode alterar a distribuição das classes; por outro lado, não inventa uma resolução para rótulos contraditórios.
- A política IQR é auditável, mas não garante detecção de erros: sinaliza casos estatísticos para revisão, sem determinar sua validade.
- As conversões atuais dependem de premissas explícitas, ainda não confirmadas na fonte. Erros nessas premissas mudariam os valores e interpretações das features e devem ser resolvidos antes de ampliar o conjunto ou considerar uso operacional.

## Alternativas consideradas

- **Manter todas as duplicatas:** rejeitada para o benchmark, pois grupos repetidos poderiam pesar desproporcionalmente na avaliação.
- **Resolver rótulos conflitantes por maioria ou ordem de ocorrência:** rejeitada por ocultar a inconsistência sem evidência para desempate.
- **Remover ou winsorizar outliers automaticamente:** rejeitada por não haver validação de domínio suficiente para justificar essa alteração.
- **Excluir imediatamente as features com unidade não confirmada:** não adotada nesta execução exploratória para manter o esquema inicialmente pretendido; a limitação fica registrada e é um bloqueio para interpretar o artefato como validado.
