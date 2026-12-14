import subprocess
import sys
from pathlib import Path

from ingest.parse_docling import read_blocks_jsonl, write_blocks_jsonl
from ingest.schemas import BlockRecord

DEFAULT_FILTER_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "filtro_blocos.py"


def run_block_filter(
    input_blocks_path: Path,
    kept_blocks_path: Path,
    dropped_blocks_path: Path,
    filter_script_path: Path | None = None,
    keep_cross_page_duplicates: bool = True,
) -> tuple[list[BlockRecord], list[dict[str, object]]]:
    """Executa o script existente `filtro_blocos.py` mantendo os campos extras do contrato 7.1."""
    script_path = filter_script_path or DEFAULT_FILTER_SCRIPT
    if not script_path.exists():
        raise FileNotFoundError(
            f"Script obrigatório não encontrado: {script_path}. "
            "Adicione `filtro_blocos.py` em `backend/scripts/` antes de executar a Fase F2c."
        )

    kept_blocks_path.parent.mkdir(parents=True, exist_ok=True)
    dropped_blocks_path.parent.mkdir(parents=True, exist_ok=True)

    original_blocks = read_blocks_jsonl(input_blocks_path)
    by_key: dict[tuple[str, int, str, str], BlockRecord] = {
        (b.doc, b.page, b.type, b.text): b for b in original_blocks
    }

    cmd = [
        sys.executable,
        str(script_path),
        str(input_blocks_path),
        "--kept",
        str(kept_blocks_path),
        "--dropped",
        str(dropped_blocks_path),
    ]
    if keep_cross_page_duplicates:
        cmd.append("--keep-cross-page-duplicates")

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 and keep_cross_page_duplicates:
        # Fallback caso a CLI do script use outra assinatura de flags para duplicados
        fallback_cmd = [
            sys.executable,
            str(script_path),
            str(input_blocks_path),
            "--kept",
            str(kept_blocks_path),
            "--dropped",
            str(dropped_blocks_path),
        ]
        proc = subprocess.run(fallback_cmd, capture_output=True, text=True, check=False)

    if proc.returncode != 0:
        raise RuntimeError(
            f"Falha ao executar {script_path.name} (código {proc.returncode}): {proc.stderr.strip()}"
        )

    # Reanexa campos estendidos (table_markdown, section_path, etc.) caso o filtro emita apenas campos base
    kept_raw = read_blocks_jsonl(kept_blocks_path)
    enriched_kept: list[BlockRecord] = []
    for item in kept_raw:
        original = by_key.get((item.doc, item.page, item.type, item.text))
        enriched_kept.append(original if original is not None else item)
    write_blocks_jsonl(enriched_kept, kept_blocks_path)

    return enriched_kept, []
