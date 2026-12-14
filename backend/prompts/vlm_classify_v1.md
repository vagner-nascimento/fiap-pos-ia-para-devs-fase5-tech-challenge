# Prompt v1 — Classificação e Orientação de Imagem Médica

Analise a imagem extraída de um protocolo médico oficial do Ministério da Saúde e retorne EXCLUSIVAMENTE um objeto JSON válido com o seguinte esquema:

```json
{
  "category": "fluxograma | tabela | decorativa | outra",
  "orientation_deg": 0,
  "confidence": 0.95,
  "reason": "breve justificativa"
}
```

Regras:
1. `category`:
   - `fluxograma`: diagrama de decisão clínica com caixas, setas e condições.
   - `tabela`: grade com linhas e colunas contendo critérios clínicos, faixas ou dosagens.
   - `decorativa`: logotipo, capa, ícone ilustrativo ou moldura sem conteúdo clínico.
   - `outra`: foto, gráfico estatístico ou esquema anatômico não tabular.
2. `orientation_deg`: rotação horária necessária em graus (`0`, `90`, `180`, `270`) para colocar o texto da imagem na horizontal legível. Use `0` se já estiver legível na horizontal.
3. Não invente texto e não adicione markdown fora do JSON.
