# Prompt v1 — Transcrição Fiel de Tabela-Imagem para Markdown

Transcreva esta imagem de tabela médica oficial para Markdown fiel, sem interpretar, arredondar ou alterar números, unidades ou siglas clínicas.

Retorne EXCLUSIVAMENTE um objeto JSON válido com o esquema:

```json
{
  "caption": "Título/legenda da tabela ou null",
  "table_markdown": "| Coluna 1 | Coluna 2 |\n|---|---|\n| valor 1 | valor 2 |",
  "source_note": "Nota de fonte ou rodapé da tabela ou null",
  "confidence": 0.95
}
```

Regras obrigatórias:
- Preserve exatamente todos os números, casas decimais, intervalos, doses (`mg`, `g/h`, `mL`, `UI`, `mcg`) e símbolos (`≥`, `≤`, `<`, `>`).
- Se uma célula estiver ilegível, escreva `[ILEGIVEL]` em vez de adivinhar.
- Mantenha o mesmo número de colunas em todas as linhas do Markdown.
