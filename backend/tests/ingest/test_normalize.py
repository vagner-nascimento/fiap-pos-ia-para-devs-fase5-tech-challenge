from pathlib import Path

import pymupdf

from ingest.normalize import inspect_page_orientation, normalize_pdf_orientation


def _create_synthetic_pdf(path: Path) -> None:
    doc = pymupdf.open()

    # Página 1: texto normal 0°
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "Texto normal na horizontal com largura suficiente.", fontsize=12)

    # Página 2: conteúdo deitado 90° sem rotate declarado
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text(
        (200, 600),
        "Tabela deitada que precisa ser normalizada para leitura vertical.",
        fontsize=12,
        rotate=90,
    )

    # Página 3: orientação mista (50% horizontal, 50% vertical)
    p3 = doc.new_page(width=595, height=842)
    p3.insert_text((72, 100), "Bloco horizontal exatamente do mesmo tamanho.", fontsize=12, rotate=0)
    p3.insert_text((200, 600), "Bloco vertical exatamente do mesmo tamanho!!", fontsize=12, rotate=90)

    doc.save(path)
    doc.close()


def test_normalize_pdf_rotates_uniform_rotated_page_and_preserves_mixed(tmp_path: Path):
    src_pdf = tmp_path / "synthetic.pdf"
    out_pdf = tmp_path / "synthetic_norm.pdf"
    _create_synthetic_pdf(src_pdf)

    report = normalize_pdf_orientation(src_pdf, out_pdf, doc_id="SYNTH_DOC")
    assert out_pdf.exists()
    assert report["total_pages"] == 3

    pages = {p["page"]: p for p in report["pages"]}
    assert pages[1]["apparent_orientation_after"] == 0
    assert pages[1]["rotation_applied"] == 0

    assert pages[2]["apparent_orientation_before"] != 0
    assert pages[2]["apparent_orientation_after"] == 0
    assert pages[2]["rotation_applied"] != 0

    assert "ORIENTACAO_MISTA" in pages[3]["flags"]
    assert pages[3]["rotation_applied"] == 0

    # Confirma reabrindo o PDF salvo
    reopened = pymupdf.open(out_pdf)
    try:
        assert inspect_page_orientation(reopened[1])["apparent_orientation"] == 0
    finally:
        reopened.close()
