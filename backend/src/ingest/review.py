import csv
import html
import re
from datetime import UTC, datetime
from pathlib import Path

from infra.database.repositories.rag_review_repository import RagReviewRepository
from ingest.parse_docling import write_blocks_jsonl
from ingest.schemas import BlockRecord
from models.database.rag import RagReviewItemDocument

DOSAGE_KEYWORD_RE = re.compile(
    r"(?:(?<!\w)mg(?!\w)|g/h|(?<!\w)ml(?!\w)|(?<!\w)ui(?!\w)|(?<!\w)dose(?:s)?(?!\w)|(?<!\w)mcg(?!\w))",
    re.IGNORECASE,
)
NUMBER_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)?")


def is_dosage_table(block: BlockRecord) -> bool:
    """Detecta tabelas com indicação de dosagem/posologia para gate IN-13."""
    if block.type != "table":
        return False
    corpus = "\n".join(filter(None, [block.caption, block.text, block.table_markdown]))
    return bool(DOSAGE_KEYWORD_RE.search(corpus))


def requires_human_review(block: BlockRecord) -> bool:
    """Determina se o bloco exige revisão manual obrigatória (D9 / IN-13)."""
    if block.extraction_method == "vlm":
        return True
    if is_dosage_table(block):
        return True
    return False


def has_native_vlm_divergence(vlm_block: BlockRecord, native_text: str | None) -> bool:
    """Compara números entre transcrição VLM e texto nativo co-localizado (IN-14)."""
    if not native_text:
        return False
    vlm_content = "\n".join(
        filter(None, [vlm_block.table_markdown, vlm_block.description, " ".join(vlm_block.flow_steps)])
    )
    native_nums = set(NUMBER_TOKEN_RE.findall(native_text))
    vlm_nums = set(NUMBER_TOKEN_RE.findall(vlm_content))
    if not native_nums and not vlm_nums:
        return False
    return native_nums != vlm_nums


def build_review_items(
    blocks: list[BlockRecord],
    native_text_by_page: dict[tuple[str, int], str] | None = None,
) -> list[tuple[BlockRecord, RagReviewItemDocument]]:
    """Seleciona blocos sujeitos à revisão humana e constrói os registros de auditoria."""
    items: list[tuple[BlockRecord, RagReviewItemDocument]] = []
    lookup = native_text_by_page or {}

    for block in blocks:
        if not requires_human_review(block):
            continue
        dosage = is_dosage_table(block)
        divergence = (
            has_native_vlm_divergence(block, lookup.get((block.doc, block.page)))
            if block.extraction_method == "vlm"
            else False
        )
        review_doc = RagReviewItemDocument(
            block_id=block.block_id,
            doc=block.doc,
            page=block.page,
            page_label=block.page_label,
            type=block.type,
            extraction_method=block.extraction_method,
            is_dosage=dosage,
            divergence_alert=divergence,
            status="approved" if block.reviewed is True else "pending",
            reviewed_by=block.reviewed_by,
        )
        items.append((block, review_doc))
    return items


def _render_block_preview(block: BlockRecord) -> str:
    if block.table_markdown:
        return block.table_markdown
    if block.flow_mermaid or block.flow_steps:
        steps = "\n".join(f"- {s}" for s in block.flow_steps)
        return "\n\n".join(filter(None, [block.flow_mermaid, steps, block.description]))
    return block.text


def export_review_package(
    blocks: list[BlockRecord],
    review_dir: Path,
    images_root: Path | None = None,
    native_text_by_page: dict[tuple[str, int], str] | None = None,
) -> tuple[Path, Path]:
    """Gera pacote de revisão visual (`review_package.html`) e planilha (`review_decisions.csv`)."""
    review_dir.mkdir(parents=True, exist_ok=True)
    selected = build_review_items(blocks, native_text_by_page=native_text_by_page)

    csv_path = review_dir / "review_decisions.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "block_id",
                "doc",
                "page",
                "page_label",
                "type",
                "extraction_method",
                "is_dosage",
                "divergence_alert",
                "status",
                "reviewed_by",
                "corrected_content",
                "notes",
            ],
        )
        writer.writeheader()
        for _, item in selected:
            writer.writerow(
                {
                    "block_id": item.block_id,
                    "doc": item.doc,
                    "page": item.page,
                    "page_label": item.page_label,
                    "type": item.type,
                    "extraction_method": item.extraction_method,
                    "is_dosage": str(item.is_dosage).lower(),
                    "divergence_alert": str(item.divergence_alert).lower(),
                    "status": item.status,
                    "reviewed_by": item.reviewed_by or "",
                    "corrected_content": "",
                    "notes": "",
                }
            )

    cards_html: list[str] = []
    for block, item in selected:
        img_rel = block.image_path or (block.image_paths[0] if block.image_paths else "")
        img_tag = (
            f'<img src="{html.escape(str((images_root / img_rel) if images_root else img_rel))}" '
            f'alt="{html.escape(block.block_id)}" style="max-width:100%;border:1px solid #ccc;">'
            if img_rel
            else "<em>Sem imagem associada (tabela nativa)</em>"
        )
        badges = []
        if item.is_dosage:
            badges.append("<span style='background:#fde8e8;padding:2px 6px;'>DOSAGEM</span>")
        if item.divergence_alert:
            badges.append("<span style='background:#fef3c7;padding:2px 6px;'>ALERTA DIVERGENCIA</span>")
        badge_html = " ".join(badges)
        preview = html.escape(_render_block_preview(block))
        cards_html.append(
            f"""
            <section style="border:1px solid #d1d5db;padding:16px;margin:16px 0;border-radius:8px;">
              <h3>{html.escape(block.block_id)} — {html.escape(block.doc)} (pág. {block.page} / rótulo {html.escape(block.page_label)}) {badge_html}</h3>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
                <div><strong>Original</strong><div>{img_tag}</div></div>
                <div><strong>Transcrição / Conteúdo</strong><pre style="white-space:pre-wrap;">{preview}</pre></div>
              </div>
            </section>
            """
        )

    html_path = review_dir / "review_package.html"
    html_doc = (
        "<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
        "<title>Pacote de Revisão — Guardiã AI (F4)</title></head>"
        "<body style='font-family:sans-serif;max-width:1280px;margin:auto;padding:24px;'>"
        "<h1>Pacote de Revisão Humana (Gate IN-13)</h1>"
        f"<p>Total de itens para revisão: <strong>{len(selected)}</strong></p>"
        + "\n".join(cards_html)
        + "</body></html>"
    )
    html_path.write_text(html_doc, encoding="utf-8")
    return html_path, csv_path


def apply_review_decisions(
    blocks: list[BlockRecord],
    decisions_csv: Path,
    output_blocks_path: Path,
    review_repo: RagReviewRepository | None = None,
    persist_mongo: bool = True,
) -> list[BlockRecord]:
    """Aplica decisões humanas do CSV, persiste no MongoDB e aplica status para o gate IN-13."""
    decisions: dict[str, dict[str, str]] = {}
    if decisions_csv.exists():
        with decisions_csv.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                decisions[row["block_id"]] = row

    reviewed_blocks: list[BlockRecord] = []
    mongo_items: list[RagReviewItemDocument] = []
    now = datetime.now(UTC)

    for block in blocks:
        updated = block.model_copy(deep=True)
        needs_review = requires_human_review(updated)

        if not needs_review:
            if updated.type == "table":
                updated.reviewed = "auto"
            else:
                updated.reviewed = True if updated.reviewed is True else "auto"
            reviewed_blocks.append(updated)
            continue

        row = decisions.get(updated.block_id)
        if row:
            status = (row.get("status") or "pending").strip().lower()
            reviewer = (row.get("reviewed_by") or "").strip() or None
            corrected = (row.get("corrected_content") or "").strip() or None
            notes = (row.get("notes") or "").strip() or None

            if status in ("approved", "corrected") and reviewer:
                updated.reviewed = True
                updated.reviewed_by = reviewer
                if corrected:
                    if updated.type == "table":
                        updated.table_markdown = corrected
                    else:
                        updated.description = corrected
                        updated.text = corrected
            else:
                updated.reviewed = False
                updated.reviewed_by = reviewer

            mongo_items.append(
                RagReviewItemDocument(
                    block_id=updated.block_id,
                    doc=updated.doc,
                    page=updated.page,
                    page_label=updated.page_label,
                    type=updated.type,
                    extraction_method=updated.extraction_method,
                    is_dosage=is_dosage_table(updated),
                    divergence_alert=row.get("divergence_alert", "false").lower() == "true",
                    status=status if status in ("pending", "approved", "corrected", "rejected") else "pending",
                    reviewed_by=reviewer,
                    reviewed_at=now if updated.reviewed is True else None,
                    corrected_content=corrected,
                    notes=notes,
                )
            )
        else:
            # Sem registro aprovado explícito: bloqueado pelo gate IN-13
            if updated.reviewed is not True:
                updated.reviewed = False

        reviewed_blocks.append(updated)

    if persist_mongo and mongo_items:
        repo = review_repo or RagReviewRepository()
        repo.upsert_many(mongo_items)

    write_blocks_jsonl(reviewed_blocks, output_blocks_path)
    return reviewed_blocks


def is_block_allowed_for_index(block: BlockRecord) -> bool:
    """Gate IN-13: blocos VLM e tabelas de dosagem só entram no índice se `reviewed is True`."""
    if requires_human_review(block):
        return block.reviewed is True
    return block.reviewed in (True, "auto")
