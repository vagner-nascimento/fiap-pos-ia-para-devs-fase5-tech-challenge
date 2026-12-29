import csv
import json
from pathlib import Path

from ingest.chunk import build_chunks_from_blocks
from ingest.review import (
    apply_review_decisions,
    export_review_package,
    is_block_allowed_for_index,
    is_dosage_table,
)
from ingest.schemas import BlockRecord


class _FakeReviewRepo:
    def __init__(self) -> None:
        self.items = []

    def upsert_many(self, items):
        self.items.extend(items)
        return len(items)


def test_dosage_detection_and_gate_in13(tmp_path: Path):
    dosage_table = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="blk_dosage",
        page=120,
        page_label="118",
        type="table",
        caption="Esquema de sulfato de magnésio",
        table_markdown="| Fármaco | Dose |\n|---|---|\n| Sulfato de magnésio | 4 g EV + 1 g/h |",
        extraction_method="native",
    )
    normal_table = BlockRecord(
        doc="MS_PRENATAL_BAIXO_RISCO_2013",
        block_id="blk_imc",
        page=76,
        page_label="75",
        type="table",
        caption="Tabela 1 – IMC por semana gestacional",
        table_markdown="| Semana | IMC |\n|---|---|\n| 28 | 22.0 - 26.9 |",
        extraction_method="native",
    )
    vlm_flow = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="blk_vlm_flow",
        page=90,
        page_label="88",
        type="figure",
        flow_mermaid="flowchart TD\nA-->B",
        flow_steps=["Se PA >= 140/90 -> então investigar proteinúria"],
        description="Fluxograma de investigação.",
        extraction_method="vlm",
    )

    assert is_dosage_table(dosage_table) is True
    assert is_dosage_table(normal_table) is False

    html_path, csv_path = export_review_package(
        [dosage_table, normal_table, vlm_flow],
        review_dir=tmp_path / "review",
    )
    assert html_path.exists()
    assert (tmp_path / "review" / "corrections").is_dir()
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    # Apenas tabela de dosagem e bloco VLM entram na fila de revisão manual
    assert {r["block_id"] for r in rows} == {"blk_dosage", "blk_vlm_flow"}

    # Simula aprovação apenas do VLM; dosagem permanece pending
    for r in rows:
        if r["block_id"] == "blk_vlm_flow":
            r["status"] = "approved"
            r["reviewed_by"] = "Dr. Paulo"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    fake_repo = _FakeReviewRepo()
    reviewed = apply_review_decisions(
        [dosage_table, normal_table, vlm_flow],
        decisions_csv=csv_path,
        output_blocks_path=tmp_path / "blocks_reviewed.jsonl",
        review_repo=fake_repo,
        persist_mongo=True,
    )
    by_id = {b.block_id: b for b in reviewed}

    assert is_block_allowed_for_index(by_id["blk_dosage"]) is False
    assert by_id["blk_imc"].reviewed == "auto"
    assert is_block_allowed_for_index(by_id["blk_imc"]) is True
    assert by_id["blk_vlm_flow"].reviewed is True
    assert is_block_allowed_for_index(by_id["blk_vlm_flow"]) is True

    chunks, blocked = build_chunks_from_blocks(reviewed)
    assert blocked == ["blk_dosage"]
    assert {c.doc for c in chunks} == {"MS_PRENATAL_BAIXO_RISCO_2013", "MS_ALTO_RISCO_2022"}
    assert len(fake_repo.items) == 2


def test_review_supports_inline_mermaid_and_correction_files(tmp_path: Path):
    flow_inline = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="blk_flow_inline",
        page=10,
        page_label="10",
        type="figure",
        flow_mermaid="flowchart TD\nA[Quebrado",
        flow_steps=["Se X -> então Y"],
        description="Descrição preservada.",
        extraction_method="vlm",
    )
    flow_mmd = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="blk_flow_mmd",
        page=11,
        page_label="11",
        type="figure",
        flow_mermaid="flowchart TD\nA[Antigo]",
        flow_steps=["Passo antigo"],
        description="Fluxo via .mmd",
        extraction_method="vlm",
    )
    flow_json = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="blk_flow_json",
        page=12,
        page_label="12",
        type="figure",
        flow_mermaid="flowchart TD\nA[Errado]",
        flow_steps=["Errado"],
        description="Errado",
        extraction_method="vlm",
    )
    tbl_md = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="blk_tbl_md",
        page=13,
        page_label="13",
        type="table",
        table_markdown="| Fármaco | Dose |\n|---|---|\n| X | 1 mg |",
        extraction_method="native",
    )

    review_dir = tmp_path / "review"
    corr_dir = review_dir / "corrections"
    corr_dir.mkdir(parents=True)
    (corr_dir / "blk_flow_mmd.mmd").write_text(
        "```mermaid\nflowchart TD\nA[Corrigido] --> B[Fim]\n```",
        encoding="utf-8",
    )
    (corr_dir / "blk_flow_json.json").write_text(
        json.dumps(
            {
                "flow_mermaid": "flowchart LR\nX[Inicio] --> Y[Conduta]",
                "flow_steps": ["Se X -> então Conduta"],
                "description": "Descrição corrigida.",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (corr_dir / "blk_tbl_md.md").write_text(
        "| Fármaco | Dose |\n|---|---|\n| Sulfato Mg | 4 g EV |",
        encoding="utf-8",
    )

    _, csv_path = export_review_package(
        [flow_inline, flow_mmd, flow_json, tbl_md],
        review_dir=review_dir,
    )
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["status"] = "corrected"
        r["reviewed_by"] = "Luiz"
        if r["block_id"] == "blk_flow_inline":
            r["corrected_content"] = "```mermaid\nflowchart TD\nA[Corrigido] --> B[OK]\n```"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    fake_repo = _FakeReviewRepo()
    reviewed = apply_review_decisions(
        [flow_inline, flow_mmd, flow_json, tbl_md],
        decisions_csv=csv_path,
        output_blocks_path=tmp_path / "blocks_reviewed.jsonl",
        review_repo=fake_repo,
        persist_mongo=True,
    )
    by_id = {b.block_id: b for b in reviewed}

    assert by_id["blk_flow_inline"].flow_mermaid == "flowchart TD\nA[Corrigido] --> B[OK]"
    assert by_id["blk_flow_inline"].description == "Descrição preservada."
    assert by_id["blk_flow_mmd"].flow_mermaid == "flowchart TD\nA[Corrigido] --> B[Fim]"
    assert by_id["blk_flow_json"].flow_mermaid == "flowchart LR\nX[Inicio] --> Y[Conduta]"
    assert by_id["blk_flow_json"].flow_steps == ["Se X -> então Conduta"]
    assert by_id["blk_flow_json"].description == "Descrição corrigida."
    assert "4 g EV" in (by_id["blk_tbl_md"].table_markdown or "")
