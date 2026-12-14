from ingest.chunk import build_chunks_from_blocks
from ingest.schemas import BlockRecord


def test_chunking_preserves_tables_repeats_header_when_split_and_separates_text_for_index():
    big_rows = "\n".join(f"| {i} | Valor {i} | Descricao clinica detalhada linha {i} |" for i in range(1, 60))
    big_table = BlockRecord(
        doc="MS_PRENATAL_BAIXO_RISCO_2013",
        block_id="t_big",
        page=10,
        page_label="9",
        type="table",
        caption="Tabela longa de acompanhamento",
        section_path=["Pré-natal", "Acompanhamento"],
        table_markdown=f"| Semana | Valor | Detalhe |\n|---|---|---|\n{big_rows}",
        extraction_method="native",
        reviewed="auto",
    )
    flow = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="f_1",
        page=20,
        page_label="18",
        type="figure",
        caption="Fluxograma de acolhimento",
        section_path=["Acolhimento"],
        flow_mermaid="flowchart TD\nA-->B",
        flow_steps=["Se sangramento -> então avaliação imediata"],
        description="Acolhimento imediato.",
        extraction_method="vlm",
        reviewed=True,
        reviewed_by="Marina",
    )

    chunks, blocked = build_chunks_from_blocks([big_table, flow], max_table_tokens=200)
    assert blocked == []

    table_chunks = [c for c in chunks if c.type == "table"]
    assert len(table_chunks) > 1
    for tc in table_chunks:
        assert "| Semana | Valor | Detalhe |" in tc.content
        assert tc.text_for_index != tc.content

    figure_chunks = [c for c in chunks if c.type == "figure"]
    assert len(figure_chunks) == 1
    assert figure_chunks[0].text_for_index != figure_chunks[0].content
    assert "```mermaid" in figure_chunks[0].content
