import csv
import json
import logging
from pathlib import Path
from typing import Any

from ingest.catalog import ProtocolDocument
from ingest.normalize import load_rotation_lookup
from ingest.schemas import BlockRecord

logger = logging.getLogger(__name__)


def _load_pymupdf_table_counts(page_report_csv: Path | None) -> dict[int, int]:
    """Lê contagem de tabelas nativas do diagnóstico PyMuPDF para checagem cruzada."""
    if not page_report_csv or not page_report_csv.exists():
        return {}
    counts: dict[int, int] = {}
    with page_report_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            page_raw = row.get("page") or row.get("page_num")
            if not page_raw:
                continue
            flags = row.get("flags", "")
            for token in flags.split("|"):
                if token.startswith("TABELAS_NATIVAS_"):
                    try:
                        counts[int(page_raw)] = int(token.rsplit("_", 1)[-1])
                    except ValueError:
                        pass
    return counts


def parse_pdf_with_docling(
    doc: ProtocolDocument,
    normalized_pdf: Path,
    output_blocks_path: Path,
    rotation_map_path: Path | None = None,
    page_report_csv: Path | None = None,
    images_out_dir: Path | None = None,
) -> list[BlockRecord]:
    """Executa parsing estrutural com Docling (OCR desligado) e grava `blocks.jsonl`."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = False
    pipeline_options.do_table_structure = True
    if images_out_dir is not None:
        pipeline_options.generate_picture_images = True
        images_out_dir.mkdir(parents=True, exist_ok=True)

    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
        }
    )
    result = converter.convert(str(normalized_pdf))
    dl_doc = result.document

    rotation_lookup = load_rotation_lookup(rotation_map_path) if rotation_map_path else {}
    pymupdf_tables = _load_pymupdf_table_counts(page_report_csv)

    records: list[BlockRecord] = []
    section_stack: list[str] = []
    docling_table_counts: dict[int, int] = {}
    block_counter = 0

    for item, level in dl_doc.iterate_items():
        block_counter += 1
        label_str = str(getattr(item, "label", "text")).lower()
        prov_list = getattr(item, "prov", []) or []
        prov = prov_list[0] if prov_list else None
        page_num = int(getattr(prov, "page_no", 1) or 1)
        bbox_obj = getattr(prov, "bbox", None)
        bbox = (
            [float(bbox_obj.l), float(bbox_obj.t), float(bbox_obj.r), float(bbox_obj.b)]
            if bbox_obj is not None
            else None
        )

        rot_info = rotation_lookup.get((doc.doc_id, page_num), {})
        page_label = str(rot_info.get("page_label") or page_num)
        rotation_applied = int(rot_info.get("rotation_applied") or 0)
        flags = list(rot_info.get("flags") or [])

        block_id = f"{doc.doc_id}_p{page_num:04d}_b{block_counter:04d}"

        if "section_header" in label_str or "title" in label_str:
            text_val = (getattr(item, "text", "") or "").strip()
            depth = max(1, int(level or 1))
            section_stack = section_stack[: depth - 1] + [text_val] if text_val else section_stack
            records.append(
                BlockRecord(
                    doc=doc.doc_id,
                    block_id=block_id,
                    page=page_num,
                    page_label=page_label,
                    page_labels=[page_label],
                    type="title",
                    level=depth,
                    text=text_val,
                    bbox=bbox,
                    section_path=list(section_stack),
                    rotation_applied=rotation_applied,
                    flags=flags,
                )
            )
            continue

        if "table" in label_str:
            docling_table_counts[page_num] = docling_table_counts.get(page_num, 0) + 1
            table_md = item.export_to_markdown(doc=dl_doc) if hasattr(item, "export_to_markdown") else ""
            caption_val = getattr(item, "caption_text", None)
            caption_text = caption_val(dl_doc) if callable(caption_val) else None
            records.append(
                BlockRecord(
                    doc=doc.doc_id,
                    block_id=block_id,
                    page=page_num,
                    page_label=page_label,
                    page_labels=[page_label],
                    type="table",
                    text=(caption_text or "Tabela extraída via Docling").strip(),
                    caption=caption_text.strip() if isinstance(caption_text, str) else None,
                    table_markdown=table_md,
                    bbox=bbox,
                    section_path=list(section_stack),
                    rotation_applied=rotation_applied,
                    flags=flags,
                )
            )
            continue

        if "picture" in label_str or "figure" in label_str:
            img_rel_path: str | None = None
            if images_out_dir is not None and hasattr(item, "get_image"):
                pil_img = item.get_image(dl_doc)
                if pil_img is not None:
                    img_file = images_out_dir / f"{block_id}.png"
                    pil_img.save(img_file)
                    img_rel_path = f"docling/{doc.doc_id}/{img_file.name}"
            records.append(
                BlockRecord(
                    doc=doc.doc_id,
                    block_id=block_id,
                    page=page_num,
                    page_label=page_label,
                    page_labels=[page_label],
                    type="figure",
                    text=(getattr(item, "text", "") or "").strip(),
                    bbox=bbox,
                    section_path=list(section_stack),
                    image_path=img_rel_path,
                    image_paths=[img_rel_path] if img_rel_path else [],
                    rotation_applied=rotation_applied,
                    flags=flags,
                )
            )
            continue

        mapped_type: Any = "list_item" if "list_item" in label_str else (
            "caption" if "caption" in label_str else (
                "page_header" if "page_header" in label_str else (
                    "page_footer" if "page_footer" in label_str else "text"
                )
            )
        )
        text_val = (getattr(item, "text", "") or "").strip()
        if not text_val:
            continue
        records.append(
            BlockRecord(
                doc=doc.doc_id,
                block_id=block_id,
                page=page_num,
                page_label=page_label,
                page_labels=[page_label],
                type=mapped_type,
                level=int(level) if level is not None else None,
                text=text_val,
                bbox=bbox,
                section_path=list(section_stack),
                rotation_applied=rotation_applied,
                flags=flags,
            )
        )

    for page_num, pymupdf_cnt in pymupdf_tables.items():
        if pymupdf_cnt > 0 and docling_table_counts.get(page_num, 0) == 0:
            logger.warning(
                "[%s] Checagem cruzada: PyMuPDF reportou %d tabela(s) na pág %d, Docling reportou 0.",
                doc.doc_id,
                pymupdf_cnt,
                page_num,
            )

    write_blocks_jsonl(records, output_blocks_path)
    return records


def write_blocks_jsonl(blocks: list[BlockRecord], output_path: Path) -> Path:
    """Escreve lista de blocos no formato JSONL (1 bloco por linha)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        for block in blocks:
            fh.write(json.dumps(block.model_dump(mode="json"), ensure_ascii=False) + "\n")
    return output_path


def read_blocks_jsonl(input_path: Path) -> list[BlockRecord]:
    """Lê blocos de um arquivo JSONL validando o contrato `BlockRecord`."""
    if not input_path.exists():
        return []
    blocks: list[BlockRecord] = []
    with input_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                blocks.append(BlockRecord(**json.loads(stripped)))
    return blocks
