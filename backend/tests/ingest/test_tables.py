from ingest.schemas import BlockRecord
from ingest.tables import format_markdown_table, merge_multipage_tables, validate_table


def _make_imc_md(weeks: range) -> str:
    headers = ["Semana gestacional", "Baixo peso", "Adequado", "Sobrepeso", "Obesidade"]
    rows = [[str(w), "19.9", "20.0 - 24.9", "25.0 - 28.0", "28.1"] for w in weeks]
    return format_markdown_table(headers=headers, rows=rows)


def test_merge_multipage_imc_table_37_rows_contiguous():
    b1 = BlockRecord(
        doc="MS_PRENATAL_BAIXO_RISCO_2013",
        block_id="b1",
        page=1,
        page_label="75",
        type="table",
        caption="Tabela 1 – Avaliação do estado nutricional da gestante segundo o IMC por semana gestacional",
        section_path=["Avaliação nutricional"],
        table_markdown=_make_imc_md(range(6, 33)),
        flags=["TABELA_CONTINUA_NA_PROXIMA"],
    )
    tail_marker = BlockRecord(
        doc="MS_PRENATAL_BAIXO_RISCO_2013",
        block_id="m1",
        page=1,
        page_label="75",
        type="text",
        section_path=["Avaliação nutricional"],
        text="continua",
    )
    head_marker = BlockRecord(
        doc="MS_PRENATAL_BAIXO_RISCO_2013",
        block_id="m2",
        page=2,
        page_label="76",
        type="text",
        section_path=["Avaliação nutricional"],
        text="continuação",
    )
    b2 = BlockRecord(
        doc="MS_PRENATAL_BAIXO_RISCO_2013",
        block_id="b2",
        page=2,
        page_label="76",
        type="table",
        section_path=["Avaliação nutricional"],
        table_markdown=_make_imc_md(range(33, 43)),
        source_note="Fonte: (ATALAH et al., 1997, p. 1429-1436)",
        flags=["TABELA_CONTINUACAO_DA_ANTERIOR"],
    )

    merged = merge_multipage_tables([b1, tail_marker, head_marker, b2])
    assert len(merged) == 1
    table_blk = merged[0]
    assert table_blk.page == 1
    assert table_blk.page_end == 2
    assert table_blk.page_labels == ["75", "76"]
    assert table_blk.row_count == 37
    assert "Fonte: (ATALAH" in (table_blk.table_markdown or "")

    report = validate_table(table_blk.table_markdown or "")
    assert report.is_valid is True
    assert report.column_count == 5
    assert report.row_count == 37


def test_regression_distinct_tables_with_same_header_are_not_merged():
    t1 = BlockRecord(
        doc="DOC",
        block_id="t1",
        page=10,
        page_label="10",
        type="table",
        section_path=["Capítulo 1"],
        table_markdown="| Critério | Conduta |\n|---|---|\n| PA 140/90 | Observar |",
    )
    new_heading = BlockRecord(
        doc="DOC",
        block_id="h2",
        page=11,
        page_label="11",
        type="title",
        section_path=["Capítulo 2"],
        text="Capítulo 2 — Diabetes",
    )
    t2 = BlockRecord(
        doc="DOC",
        block_id="t2",
        page=11,
        page_label="11",
        type="table",
        section_path=["Capítulo 2"],
        table_markdown="| Critério | Conduta |\n|---|---|\n| Glicemia >= 92 | Dieta |",
    )

    merged = merge_multipage_tables([t1, new_heading, t2])
    tables = [b for b in merged if b.type == "table"]
    assert len(tables) == 2


def test_validator_detects_missing_week_and_column_mismatch():
    bad_md = (
        "| Semana | Valor |\n"
        "|---|---|\n"
        "| 6 | 20.0 |\n"
        "| 8 | 20.5 |\n"
        "| 9 | 21.0 | extra |"
    )
    report = validate_table(bad_md)
    assert report.is_valid is False
    assert any("Descontinuidade" in a for a in report.anomalies)
    assert any("3 colunas" in a for a in report.anomalies)
