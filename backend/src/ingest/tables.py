import re
from dataclasses import dataclass, field

from ingest.schemas import BlockRecord

CONTINUATION_TAIL_RE = re.compile(r"\bcontinua\b", re.IGNORECASE)
CONTINUATION_HEAD_RE = re.compile(r"\bcontinua[çc][aã]o\b", re.IGNORECASE)


@dataclass
class TableValidationReport:
    """Resultado da validação estrutural de uma tabela Markdown."""

    is_valid: bool
    column_count: int
    row_count: int
    anomalies: list[str] = field(default_factory=list)


def parse_markdown_table(table_md: str) -> tuple[list[str], list[list[str]]]:
    """Extrai cabeçalho e linhas de dados de uma tabela em Markdown."""
    lines = [line.strip() for line in table_md.splitlines() if line.strip().startswith("|")]
    if len(lines) < 2:
        return [], []

    def _split_row(row_line: str) -> list[str]:
        stripped = row_line.strip().strip("|")
        return [cell.strip() for cell in stripped.split("|")]

    headers = _split_row(lines[0])
    # Ignora linha separadora |---|---|
    data_start = 2 if re.fullmatch(r"[\s|:-]+", lines[1]) else 1
    rows = [_split_row(line) for line in lines[data_start:]]
    return headers, rows


def format_markdown_table(
    headers: list[str],
    rows: list[list[str]],
    caption: str | None = None,
    section_path: list[str] | None = None,
    source_note: str | None = None,
) -> str:
    """Formata tabela Markdown completa com contexto de seção, legenda e fonte."""
    parts: list[str] = []
    if section_path:
        parts.append(f"Seção: {' > '.join(section_path)}")
    if caption:
        parts.append(caption.strip())

    header_line = "| " + " | ".join(headers) + " |"
    separator_line = "| " + " | ".join("---" for _ in headers) + " |"
    row_lines = ["| " + " | ".join(row) + " |" for row in rows]
    parts.append("\n".join([header_line, separator_line, *row_lines]))

    if source_note:
        parts.append(source_note.strip())
    return "\n\n".join(parts)


def normalize_headers(headers: list[str]) -> tuple[str, ...]:
    """Normaliza cabeçalhos para comparação entre páginas consecutivas."""
    return tuple(re.sub(r"\s+", " ", h.strip().lower()) for h in headers)


def validate_table(table_md: str) -> TableValidationReport:
    """Valida consistência de colunas e continuidade inteira na 1ª coluna quando aplicável."""
    headers, rows = parse_markdown_table(table_md)
    if not headers:
        return TableValidationReport(
            is_valid=False,
            column_count=0,
            row_count=0,
            anomalies=["Cabeçalho ausente ou tabela Markdown inválida."],
        )

    expected_cols = len(headers)
    anomalies: list[str] = []
    first_col_ints: list[int] = []

    for idx, row in enumerate(rows, start=1):
        if len(row) != expected_cols:
            anomalies.append(
                f"Linha {idx} possui {len(row)} colunas; esperado {expected_cols}."
            )
        if row:
            first_cell = row[0].strip()
            if re.fullmatch(r"\d+", first_cell):
                first_col_ints.append(int(first_cell))

    # Só checa continuidade numérica se a maioria das linhas usar inteiro na 1ª coluna
    if rows and len(first_col_ints) >= max(3, int(len(rows) * 0.8)):
        for prev_val, curr_val in zip(first_col_ints, first_col_ints[1:], strict=False):
            if curr_val != prev_val + 1:
                anomalies.append(
                    f"Descontinuidade na 1ª coluna: salto de {prev_val} para {curr_val}."
                )

    return TableValidationReport(
        is_valid=len(anomalies) == 0,
        column_count=expected_cols,
        row_count=len(rows),
        anomalies=anomalies,
    )


def _has_intervening_boundary(between_blocks: list[BlockRecord], prev_section: list[str], next_section: list[str]) -> bool:
    """Impede união de tabelas distintas separadas por título, nova seção ou texto longo."""
    if prev_section and next_section and prev_section != next_section:
        return True
    for blk in between_blocks:
        if blk.type == "title":
            return True
        if blk.type in ("text", "list_item"):
            txt = blk.text.strip()
            if not txt:
                continue
            if CONTINUATION_TAIL_RE.search(txt) or CONTINUATION_HEAD_RE.search(txt):
                continue
            if len(txt) > 30:
                return True
    return False


def merge_multipage_tables(
    blocks: list[BlockRecord],
    known_pairs: set[tuple[str, int, int]] | None = None,
) -> list[BlockRecord]:
    """Une tabelas multipágina consecutivas preservando cabeçalho único e metadados."""
    result: list[BlockRecord] = []
    i = 0
    total = len(blocks)

    while i < total:
        current = blocks[i]
        if current.type != "table" or not current.table_markdown:
            result.append(current)
            i += 1
            continue

        merged = current.model_copy(deep=True)
        if not merged.page_labels and merged.page_label:
            merged.page_labels = [merged.page_label]
        if merged.page_end is None:
            merged.page_end = merged.page

        headers_a, rows_a = parse_markdown_table(merged.table_markdown)
        norm_a = normalize_headers(headers_a)

        j = i + 1
        while j < total:
            between: list[BlockRecord] = []
            k = j
            while k < total and blocks[k].type != "table":
                between.append(blocks[k])
                k += 1

            if k >= total:
                break

            candidate = blocks[k]
            if candidate.doc != merged.doc or candidate.page != (merged.page_end or merged.page) + 1:
                break
            if not candidate.table_markdown:
                break
            if _has_intervening_boundary(between, merged.section_path, candidate.section_path):
                break

            headers_b, rows_b = parse_markdown_table(candidate.table_markdown)
            norm_b = normalize_headers(headers_b)

            pair_hint = bool(
                known_pairs and (merged.doc, merged.page_end or merged.page, candidate.page) in known_pairs
            )
            flag_hint = (
                "TABELA_CONTINUA_NA_PROXIMA" in merged.flags
                or "TABELA_CONTINUACAO_DA_ANTERIOR" in candidate.flags
            )
            header_match = bool(norm_a) and norm_a == norm_b

            if not (header_match or pair_hint or flag_hint):
                break
            if not header_match and len(headers_a) != len(headers_b):
                break

            rows_a.extend(rows_b)
            merged.page_end = candidate.page
            if candidate.page_label and candidate.page_label not in merged.page_labels:
                merged.page_labels.append(candidate.page_label)
            for img in candidate.image_paths or ([candidate.image_path] if candidate.image_path else []):
                if img and img not in merged.image_paths:
                    merged.image_paths.append(img)
            if candidate.source_note and not merged.source_note:
                merged.source_note = candidate.source_note
            if candidate.caption and not merged.caption:
                merged.caption = candidate.caption

            # Atualiza bloco de continuação consumido e segue procurando próximas páginas
            j = k + 1

        merged.row_count = len(rows_a)
        merged.table_markdown = format_markdown_table(
            headers=headers_a,
            rows=rows_a,
            caption=merged.caption,
            section_path=merged.section_path,
            source_note=merged.source_note,
        )
        merged.text = merged.caption or merged.text
        result.append(merged)
        i = j

    return result
