from pathlib import Path

from ingest.filter_adapter import run_block_filter
from ingest.parse_docling import write_blocks_jsonl
from ingest.schemas import BlockRecord


def test_filter_adapter_integrates_filtro_blocos_and_cross_page_duplicates(tmp_path: Path):
    blocks = [
        # Capa / expediente nas primeiras 12 páginas -> deve ser descartado
        BlockRecord(
            doc="DOC",
            block_id="b1",
            page=2,
            type="text",
            text="Ficha catalografica elaboracao distribuicao e informacoes ISBN 978-85-334.",
        ),
        # Sumário -> descartado
        BlockRecord(
            doc="DOC",
            block_id="b2",
            page=4,
            type="text",
            text="1 Introducao .......... 10\n2 Pre-natal .......... 15\n3 Risco .......... 22\n4 Condutas .......... 30",
        ),
        # Conteúdo clínico página 15 e repetido idêntico na página 25
        BlockRecord(
            doc="DOC",
            block_id="b3",
            page=15,
            type="text",
            text="Gestante com pressao arterial igual ou superior a 140/90 mmHg merece reavaliacao.",
            section_path=["Hipertensão"],
        ),
        BlockRecord(
            doc="DOC",
            block_id="b4",
            page=25,
            type="text",
            text="Gestante com pressao arterial igual ou superior a 140/90 mmHg merece reavaliacao.",
            section_path=["Condutas"],
        ),
        # Tabela curta (< 40 chars) nunca pode ser cortada por tamanho
        BlockRecord(
            doc="DOC",
            block_id="b5",
            page=26,
            type="table",
            text="Tabela 1",
            table_markdown="| PA | Conduta |\n|---|---|\n| 140/90 | Avaliar |",
        ),
        # Seção descartável seguida de novo capítulo de nível igual
        BlockRecord(
            doc="DOC",
            block_id="b6",
            page=30,
            type="title",
            level=1,
            text="Referencias Bibliograficas",
        ),
        BlockRecord(
            doc="DOC",
            block_id="b7",
            page=30,
            type="text",
            text="BRASIL. Ministerio da Saude. Caderno de Atencao Basica n. 32. Brasilia, 2013.",
        ),
        BlockRecord(
            doc="DOC",
            block_id="b8",
            page=31,
            type="title",
            level=1,
            text="Protocolo Clinico Adicional",
        ),
        BlockRecord(
            doc="DOC",
            block_id="b9",
            page=31,
            type="text",
            text=(
                "Orientacao clinica importante apos a secao de referencias bibliograficas: "
                "gestantes com sinais de alerta devem ser encaminhadas imediatamente para avaliacao obstetrica."
            ),
        ),
    ]

    in_path = tmp_path / "blocks.jsonl"
    kept_keep_dups = tmp_path / "kept_keep_dups.jsonl"
    dropped_keep_dups = tmp_path / "dropped_keep_dups.jsonl"
    write_blocks_jsonl(blocks, in_path)

    kept, dropped = run_block_filter(
        in_path,
        kept_keep_dups,
        dropped_keep_dups,
        keep_cross_page_duplicates=True,
    )
    kept_ids = [b.block_id for b in kept]
    assert kept_ids == ["b3", "b4", "b5", "b8", "b9"]
    # Preserva campos extras do contrato 7.1 após o filtro
    table_blk = next(b for b in kept if b.block_id == "b5")
    assert table_blk.table_markdown is not None
    assert any(d["block_id"] == "b1" for d in dropped)
    assert any(d["block_id"] == "b6" for d in dropped)

    # Quando keep_cross_page_duplicates=False, b4 (pág 25) é descartado como duplicado
    kept_no_dups = tmp_path / "kept_no_dups.jsonl"
    dropped_no_dups = tmp_path / "dropped_no_dups.jsonl"
    kept2, dropped2 = run_block_filter(
        in_path,
        kept_no_dups,
        dropped_no_dups,
        keep_cross_page_duplicates=False,
    )
    assert [b.block_id for b in kept2] == ["b3", "b5", "b8", "b9"]
    assert any(d["block_id"] == "b4" and d["drop_reason"] == "duplicado" for d in dropped2)
