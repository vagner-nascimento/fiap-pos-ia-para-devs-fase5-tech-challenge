import argparse
import logging
import subprocess
import sys
from pathlib import Path

from infra.rag.config import get_rag_settings
from ingest.build_index import build_index_from_chunks
from ingest.catalog import resolve_pdf_paths
from ingest.chunk import run_chunking
from ingest.filter_adapter import run_block_filter
from ingest.normalize import normalize_pdf_orientation, save_rotation_map
from ingest.parse_docling import parse_pdf_with_docling, read_blocks_jsonl, write_blocks_jsonl
from ingest.review import apply_review_decisions, export_review_package
from ingest.tables import merge_multipage_tables
from ingest.vlm import ImagePrefilterConfig, VlmProcessor
from observability.logger import configure_logger

logger = logging.getLogger(__name__)
STAGES = ("f0", "f1", "f2", "f2b", "f2c", "f3", "f4-export", "f4-apply", "f5", "f6")
DIAGNOSTICO_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "diagnostico_pdf.py"


def _selected_stages(stage_from: str, stage_to: str) -> list[str]:
    start = STAGES.index(stage_from)
    end = STAGES.index(stage_to)
    if start > end:
        raise ValueError(f"Intervalo inválido de estágios: {stage_from} -> {stage_to}")
    return list(STAGES[start : end + 1])


def main() -> None:
    configure_logger()
    parser = argparse.ArgumentParser(description="Orquestrador CLI do pipeline de ingestão Guardiã AI.")
    parser.add_argument("--from", dest="stage_from", choices=STAGES, default="f0")
    parser.add_argument("--to", dest="stage_to", choices=STAGES, default="f6")
    parser.add_argument("--keep-cross-page-duplicates", action="store_true", default=True)
    parser.add_argument(
        "--vlm-dry-run",
        action="store_true",
        default=False,
        help="Executa apenas o pré-filtro local na F3 (sem chamar API de VLM) e gera galeria HTML.",
    )
    parser.add_argument(
        "--no-vlm-ocr-filter",
        action="store_true",
        default=False,
        help="Desabilita a pré-checagem de texto via RapidOCR na triagem pré-VLM.",
    )
    args = parser.parse_args()

    cfg = get_rag_settings()
    data_dir = cfg.rag_data_dir
    diag_dir = data_dir / "diagnostico"
    norm_dir = data_dir / "normalized"
    blocks_dir = data_dir / "blocks"
    review_dir = data_dir / "review"
    index_dir = data_dir / "index"

    docs = resolve_pdf_paths(data_dir)
    if not docs:
        raise FileNotFoundError(f"Nenhum dos 3 PDFs oficiais encontrado em {data_dir}.")

    stages = _selected_stages(args.stage_from, args.stage_to)
    logger.info("Executando estágios: %s", ", ".join(stages))

    if "f0" in stages:
        if not DIAGNOSTICO_SCRIPT.exists():
            raise FileNotFoundError(
                f"Script obrigatório não encontrado: {DIAGNOSTICO_SCRIPT}. "
                "Adicione `diagnostico_pdf.py` em `backend/scripts/` antes de rodar F0."
            )
        cmd = [
            sys.executable,
            str(DIAGNOSTICO_SCRIPT),
            *[str(path) for _, path in docs],
            "--out",
            str(diag_dir),
            "--extract-images",
            "--previews",
            "--normalize",
        ]
        subprocess.run(cmd, check=True)

    rotation_map_path = norm_dir / "rotation_map.json"
    if "f1" in stages:
        maps = []
        for proto, pdf_path in docs:
            out_pdf = norm_dir / f"{proto.doc_id}_normalizado.pdf"
            maps.append(normalize_pdf_orientation(pdf_path, out_pdf, proto.doc_id))
        save_rotation_map(maps, rotation_map_path)

    raw_blocks_path = blocks_dir / "blocks.jsonl"
    if "f2" in stages:
        all_blocks = []
        for proto, _ in docs:
            norm_pdf = norm_dir / f"{proto.doc_id}_normalizado.pdf"
            doc_blocks_path = blocks_dir / f"{proto.doc_id}_blocks.jsonl"
            parsed = parse_pdf_with_docling(
                doc=proto,
                normalized_pdf=norm_pdf,
                output_blocks_path=doc_blocks_path,
                rotation_map_path=rotation_map_path,
                page_report_csv=diag_dir / "page_report.csv",
                images_out_dir=cfg.rag_images_dir / "docling" / proto.doc_id,
            )
            all_blocks.extend(parsed)
        write_blocks_jsonl(all_blocks, raw_blocks_path)

    merged_blocks_path = blocks_dir / "blocks_merged.jsonl"
    if "f2b" in stages:
        blocks = read_blocks_jsonl(raw_blocks_path)
        merged = merge_multipage_tables(blocks)
        write_blocks_jsonl(merged, merged_blocks_path)

    kept_blocks_path = blocks_dir / "blocks_kept.jsonl"
    dropped_blocks_path = blocks_dir / "blocks_dropped.jsonl"
    if "f2c" in stages:
        source_path = merged_blocks_path if merged_blocks_path.exists() else raw_blocks_path
        run_block_filter(
            source_path,
            kept_blocks_path,
            dropped_blocks_path,
            keep_cross_page_duplicates=args.keep_cross_page_duplicates,
        )

    vlm_blocks_path = blocks_dir / "blocks_vlm.jsonl"
    if "f3" in stages:
        processor = VlmProcessor(settings=cfg)
        kept = read_blocks_jsonl(kept_blocks_path)
        prefilter_cfg = ImagePrefilterConfig(enable_ocr_check=not args.no_vlm_ocr_filter)
        out_blocks, _ = processor.process_figure_blocks(
            blocks=kept,
            images_root=cfg.rag_images_dir,
            dry_run=args.vlm_dry_run,
            prefilter_config=prefilter_cfg,
            image_report_csv=diag_dir / "image_report.csv",
            triage_out_dir=review_dir,
        )
        if args.vlm_dry_run:
            logger.info("Modo --vlm-dry-run concluído: nenhuma chamada de API VLM foi executada.")
        else:
            write_blocks_jsonl(out_blocks, vlm_blocks_path)

    if "f4-export" in stages:
        source = vlm_blocks_path if vlm_blocks_path.exists() else kept_blocks_path
        export_review_package(
            read_blocks_jsonl(source),
            review_dir=review_dir,
            images_root=cfg.rag_images_dir,
        )

    reviewed_blocks_path = blocks_dir / "blocks_reviewed.jsonl"
    if "f4-apply" in stages:
        source = vlm_blocks_path if vlm_blocks_path.exists() else kept_blocks_path
        apply_review_decisions(
            read_blocks_jsonl(source),
            decisions_csv=review_dir / "review_decisions.csv",
            output_blocks_path=reviewed_blocks_path,
        )

    chunks_path = index_dir / "chunks.jsonl"
    if "f5" in stages:
        _, blocked = run_chunking(reviewed_blocks_path, chunks_path)
        logger.info("Chunking concluído. Blocos barrados pelo gate IN-13: %d", len(blocked))

    if "f6" in stages:
        manifest = build_index_from_chunks(
            chunks_path=chunks_path,
            manifest_out_path=index_dir / "manifest.json",
            settings=cfg,
        )
        logger.info("Índice %s publicado com %d chunks.", manifest.manifest_id, manifest.total_chunks)


if __name__ == "__main__":
    main()
