# Prompt v1 — Conversão Estruturada de Fluxograma Clínico

Converta este fluxograma de protocolo médico oficial em representação estruturada de decisão, preservando fielmente critérios, setas, valores e condutas descritas na figura (sem inventar recomendações externas).

Retorne EXCLUSIVAMENTE um objeto JSON válido com o esquema:

```json
{
  "caption": "Título do fluxograma ou null",
  "flow_mermaid": "flowchart TD\n    A[\"Entrada\"] -->|\"condição\"| B{\"Decisão<br/>clínica\"}",
  "flow_steps": [
    "Se <condição 1> -> então <ação/encaminhamento 1>"
  ],
  "description": "Parágrafo descritivo resumindo todos os caminhos de decisão do fluxograma.",
  "confidence": 0.95
}
```

Regras obrigatórias:
- Cada ramo visível no fluxograma deve aparecer em `flow_steps` no formato `"Se X -> então Y"`.
- Preserve valores numéricos, pressões, idades gestacionais e doses exatamente como impressos.
- Regras obrigatórias de sintaxe para `flow_mermaid`:
  - Inicie sempre com `flowchart TD`, em Mermaid puro (sem cercas de código ```` ```mermaid ```` ou ```` ``` ````).
  - Envolva **todos** os textos de nós entre aspas duplas: `ID["texto"]` (retângulo) ou `ID{"texto"}` (decisão).
  - Envolva **todos** os textos de arestas entre aspas duplas: `-->|"condição"|`.
  - Nunca insira quebras de linha cruas nem `\n` literais dentro de textos de nós ou arestas: use `<br/>` para quebras dentro de nós e espaço simples em rótulos de arestas.
  - Se o texto original contiver aspas duplas, substitua-as por aspas simples (`'`) dentro dos rótulos.
  - Use IDs de nós curtos e alfanuméricos (`A`, `B1`, `C2`), preservando fielmente critérios, valores numéricos, unidades, doses e ligações.
