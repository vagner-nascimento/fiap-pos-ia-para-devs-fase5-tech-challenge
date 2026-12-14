# Prompt v1 — Conversão Estruturada de Fluxograma Clínico

Converta este fluxograma de protocolo médico oficial em representação estruturada de decisão, preservando fielmente critérios, setas, valores e condutas descritas na figura (sem inventar recomendações externas).

Retorne EXCLUSIVAMENTE um objeto JSON válido com o esquema:

```json
{
  "caption": "Título do fluxograma ou null",
  "flow_mermaid": "flowchart TD\n    A[Entrada] -->|condição| B[Saída]",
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
