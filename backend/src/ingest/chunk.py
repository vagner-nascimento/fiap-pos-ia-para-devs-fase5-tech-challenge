import json
import logging
from pathlib import Path

from ingest.catalog import CATALOG_BY_ID, ProtocolDocument
from ingest.parse_docling import read_blocks_jsonl
from ingest.review import is_block_allowed_for_index
from ingest.schemas import BlockRecord, ChunkRecord
from ingest.tables import format_markdown_table, parse_markdown_table

logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    """Estimativa determinística de tokens (~1.3 tokens por palavra em PT-BR)."""
    words = len(text.split())
    return max(1, int(round(words * 1.3))) if words else 0


def _doc_meta(doc_id: str) -> ProtocolDocument:
    if doc_id in CATALOG_BY_ID:
        return CATALOG_BY_ID[doc_id]
    return ProtocolDocument(
        doc_id=doc_id,
        filename=f"{doc_id}.pdf",
        title=doc_id,
        institution="Ministério da Saúde",
        year=None,
        version="1.0",
    )


def _chunk_table_block(
    block: BlockRecord,
    meta: ProtocolDocument,
    seq: int,
    max_table_tokens: int = 1500,
    prev_intro_text: str | None = None,
) -> list[ChunkRecord]:
    raw_md = block.table_markdown or block.text
    headers, rows = parse_markdown_table(raw_md)
    section_str = " > ".join(block.section_path)
    caption = block.caption or block.text or "Tabela"
    header_summary = ", ".join(headers) if headers else ""
    index_parts = [
        f"Documento: {meta.title}",
        f"Seção: {section_str}" if section_str else "",
        f"Legenda: {caption}",
        f"Colunas: {header_summary}" if header_summary else "",
        f"Contexto: {prev_intro_text}" if prev_intro_text else "",
        f"Fonte: {block.source_note}" if block.source_note else "",
    ]
    text_for_index = " | ".join(part for part in index_parts if part)

    page_start = block.page
    page_end = block.page_end or block.page
    page_labels = block.page_labels or ([block.page_label] if block.page_label else [str(block.page)])
    image_paths = block.image_paths or ([block.image_path] if block.image_path else [])

    full_content = (
        format_markdown_table(
            headers=headers,
            rows=rows,
            caption=block.caption,
            section_path=block.section_path,
            source_note=block.source_note,
        )
        if headers
        else raw_md
    )

    if not headers or not rows or estimate_tokens(full_content) <= max_table_tokens:
        return [
            ChunkRecord(
                chunk_id=f"{block.doc}_T{seq:03d}",
                doc=block.doc,
                title=meta.title,
                institution=meta.institution,
                year=meta.year,
                version=meta.version,
                source_url=meta.source_url,
                type="table",
                page_start=page_start,
                page_end=page_end,
                page_labels=page_labels,
                section_path=block.section_path,
                caption=block.caption or caption,
                text_for_index=text_for_index,
                content=full_content,
                image_paths=image_paths,
                extraction_method=block.extraction_method,
                reviewed=block.reviewed,
                reviewed_by=block.reviewed_by,
                rotation_applied=block.rotation_applied,
                row_count=block.row_count or len(rows),
            )
        ]

    # Tabela muito grande: divide por grupos de linhas repetindo o cabeçalho
    chunks: list[ChunkRecord] = []
    batch_rows: list[list[str]] = []
    part_idx = 0

    for row in rows:
        candidate_rows = [*batch_rows, row]
        candidate_md = format_markdown_table(
            headers=headers,
            rows=candidate_rows,
            caption=block.caption,
            section_path=block.section_path,
            source_note=block.source_note,
        )
        if batch_rows and estimate_tokens(candidate_md) > max_table_tokens:
            part_idx += 1
            part_md = format_markdown_table(
                headers=headers,
                rows=batch_rows,
                caption=f"{caption} (parte {part_idx})",
                section_path=block.section_path,
                source_note=block.source_note,
            )
            chunks.append(
                ChunkRecord(
                    chunk_id=f"{block.doc}_T{seq:03d}_P{part_idx}",
                    doc=block.doc,
                    title=meta.title,
                    institution=meta.institution,
                    year=meta.year,
                    version=meta.version,
                    source_url=meta.source_url,
                    type="table",
                    page_start=page_start,
                    page_end=page_end,
                    page_labels=page_labels,
                    section_path=block.section_path,
                    caption=block.caption or caption,
                    text_for_index=f"{text_for_index} | parte {part_idx}",
                    content=part_md,
                    image_paths=image_paths,
                    extraction_method=block.extraction_method,
                    reviewed=block.reviewed,
                    reviewed_by=block.reviewed_by,
                    rotation_applied=block.rotation_applied,
                    row_count=len(batch_rows),
                )
            )
            batch_rows = [row]
        else:
            batch_rows = candidate_rows

    if batch_rows:
        part_idx += 1
        part_md = format_markdown_table(
            headers=headers,
            rows=batch_rows,
            caption=f"{caption} (parte {part_idx})",
            section_path=block.section_path,
            source_note=block.source_note,
        )
        chunks.append(
            ChunkRecord(
                chunk_id=f"{block.doc}_T{seq:03d}_P{part_idx}",
                doc=block.doc,
                title=meta.title,
                institution=meta.institution,
                year=meta.year,
                version=meta.version,
                source_url=meta.source_url,
                type="table",
                page_start=page_start,
                page_end=page_end,
                page_labels=page_labels,
                section_path=block.section_path,
                caption=block.caption or caption,
                text_for_index=f"{text_for_index} | parte {part_idx}",
                content=part_md,
                image_paths=image_paths,
                extraction_method=block.extraction_method,
                reviewed=block.reviewed,
                reviewed_by=block.reviewed_by,
                rotation_applied=block.rotation_applied,
                row_count=len(batch_rows),
            )
        )
    return chunks


def _chunk_figure_block(block: BlockRecord, meta: ProtocolDocument, seq: int) -> ChunkRecord:
    section_str = " > ".join(block.section_path)
    caption = block.caption or block.text or "Fluxograma / Figura"
    steps_md = "\n".join(f"- {step}" for step in block.flow_steps)
    content_parts = [
        f"```mermaid\n{block.flow_mermaid}\n```" if block.flow_mermaid else "",
        f"Regras de decisão:\n{steps_md}" if steps_md else "",
        block.description or block.text or "",
    ]
    content = "\n\n".join(part for part in content_parts if part.strip())

    index_parts = [
        f"Documento: {meta.title}",
        f"Seção: {section_str}" if section_str else "",
        f"Legenda: {caption}",
        block.description or "",
        " ".join(block.flow_steps),
    ]
    text_for_index = " | ".join(part for part in index_parts if part.strip())
    if text_for_index == content:
        text_for_index = f"[Índice] {text_for_index}"

    page_labels = block.page_labels or ([block.page_label] if block.page_label else [str(block.page)])
    image_paths = block.image_paths or ([block.image_path] if block.image_path else [])

    return ChunkRecord(
        chunk_id=f"{block.doc}_F{seq:03d}",
        doc=block.doc,
        title=meta.title,
        institution=meta.institution,
        year=meta.year,
        version=meta.version,
        source_url=meta.source_url,
        type="figure",
        page_start=block.page,
        page_end=block.page_end or block.page,
        page_labels=page_labels,
        section_path=block.section_path,
        caption=caption,
        text_for_index=text_for_index,
        content=content,
        image_paths=image_paths,
        extraction_method=block.extraction_method,
        reviewed=block.reviewed,
        reviewed_by=block.reviewed_by,
        rotation_applied=block.rotation_applied,
    )


def _flush_text_buffer(
    buf: list[BlockRecord],
    meta: ProtocolDocument,
    seq: int,
    max_tokens: int,
    overlap_tokens: int,
) -> list[ChunkRecord]:
    if not buf:
        return []

    chunks: list[ChunkRecord] = []
    current_blocks: list[BlockRecord] = []
    current_tokens = 0
    local_seq = seq

    def _emit(selected: list[BlockRecord], idx: int) -> ChunkRecord:
        section_path = selected[0].section_path
        section_str = " > ".join(section_path)
        body = "\n\n".join(b.text.strip() for b in selected if b.text.strip())
        prefix = f"[{meta.title}" + (f" | {section_str}]" if section_str else "]")
        text_for_index = f"{prefix}\n{body}"
        page_labels: list[str] = []
        for b in selected:
            for lbl in b.page_labels or ([b.page_label] if b.page_label else [str(b.page)]):
                if lbl not in page_labels:
                    page_labels.append(lbl)
        return ChunkRecord(
            chunk_id=f"{selected[0].doc}_P{idx:04d}",
            doc=selected[0].doc,
            title=meta.title,
            institution=meta.institution,
            year=meta.year,
            version=meta.version,
            source_url=meta.source_url,
            type="text",
            page_start=min(b.page for b in selected),
            page_end=max(b.page_end or b.page for b in selected),
            page_labels=page_labels,
            section_path=section_path,
            text_for_index=text_for_index,
            content=body,
            image_paths=[],
            extraction_method=selected[0].extraction_method,
            reviewed="auto",
        )

    for blk in buf:
        blk_tokens = estimate_tokens(blk.text)
        # Nunca quebrar bloco list_item no meio; fecha antes se passar muito do limite
        if current_blocks and (current_tokens + blk_tokens > max_tokens):
            local_seq += 1
            chunks.append(_emit(current_blocks, local_seq))

            # Mantém sobreposição de blocos inteiros até ~overlap_tokens
            overlap_buf: list[BlockRecord] = []
            overlap_acc = 0
            for prev in reversed(current_blocks):
                t = estimate_tokens(prev.text)
                if overlap_acc + t > overlap_tokens and overlap_buf:
                    break
                overlap_buf.insert(0, prev)
                overlap_acc += t
                if overlap_acc >= overlap_tokens:
                    break
            current_blocks = overlap_buf
            current_tokens = overlap_acc

        current_blocks.append(blk)
        current_tokens += blk_tokens

    if current_blocks:
        local_seq += 1
        chunks.append(_emit(current_blocks, local_seq))
    return chunks


def build_chunks_from_blocks(
    blocks: list[BlockRecord],
    max_text_tokens: int = 750,
    overlap_tokens: int = 100,
    max_table_tokens: int = 1500,
) -> tuple[list[ChunkRecord], list[str]]:
    """Converte blocos revisados em chunks tipados respeitando o gate IN-13."""
    chunks: list[ChunkRecord] = []
    blocked_ids: list[str] = []

    text_buf: list[BlockRecord] = []
    text_seq = 0
    table_seq = 0
    figure_seq = 0
    last_text_snippet: str | None = None
    last_section: list[str] | None = None
    last_doc: str | None = None

    def _flush() -> None:
        nonlocal text_buf, text_seq
        if text_buf:
            meta = _doc_meta(text_buf[0].doc)
            emitted = _flush_text_buffer(
                text_buf, meta, text_seq, max_tokens=max_text_tokens, overlap_tokens=overlap_tokens
            )
            chunks.extend(emitted)
            text_seq += len(emitted)
            text_buf = []

    for block in blocks:
        if not is_block_allowed_for_index(block):
            blocked_ids.append(block.block_id)
            logger.warning(
                "Gate IN-13 bloqueou bloco %s (%s/%s, reviewed=%s).",
                block.block_id,
                block.type,
                block.extraction_method,
                block.reviewed,
            )
            continue

        meta = _doc_meta(block.doc)
        if block.type == "table":
            _flush()
            table_seq += 1
            chunks.extend(
                _chunk_table_block(
                    block,
                    meta,
                    table_seq,
                    max_table_tokens=max_table_tokens,
                    prev_intro_text=last_text_snippet,
                )
            )
            last_text_snippet = None
            continue

        if block.type == "figure":
            _flush()
            figure_seq += 1
            chunks.append(_chunk_figure_block(block, meta, figure_seq))
            last_text_snippet = None
            continue

        if block.type in ("page_header", "page_footer"):
            continue

        if last_doc != block.doc or (last_section is not None and block.section_path != last_section):
            _flush()

        last_doc = block.doc
        last_section = list(block.section_path)
        if block.text.strip():
            text_buf.append(block)
            last_text_snippet = block.text.strip()[:200]

    _flush()
    return chunks, blocked_ids


def write_chunks_jsonl(chunks: list[ChunkRecord], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        for chunk in chunks:
            fh.write(json.dumps(chunk.model_dump(mode="json"), ensure_ascii=False) + "\n")
    return output_path


def read_chunks_jsonl(input_path: Path) -> list[ChunkRecord]:
    if not input_path.exists():
        return []
    chunks: list[ChunkRecord] = []
    with input_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                chunks.append(ChunkRecord(**json.loads(stripped)))
    return chunks


def run_chunking(
    reviewed_blocks_path: Path,
    output_chunks_path: Path,
) -> tuple[list[ChunkRecord], list[str]]:
    blocks = read_blocks_jsonl(reviewed_blocks_path)
    chunks, blocked_ids = build_chunks_from_blocks(blocks)
    write_chunks_jsonl(chunks, output_chunks_path)
    return chunks, blocked_ids
