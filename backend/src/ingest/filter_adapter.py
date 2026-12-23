import json
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

from ingest.parse_docling import read_blocks_jsonl, write_blocks_jsonl
from ingest.schemas import BlockRecord

DEFAULT_FILTER_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "filtro_blocos.py"


def _norm_text_key(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9 ]+", " ", ascii_only.lower()).strip()


def _read_raw_jsonl(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    rows: list[dict[str, object]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def run_block_filter(
    input_blocks_path: Path,
    kept_blocks_path: Path,
    dropped_blocks_path: Path,
    filter_script_path: Path | None = None,
    keep_cross_page_duplicates: bool = True,
) -> tuple[list[BlockRecord], list[dict[str, object]]]:
    """Executa `filtro_blocos.py` via `--out` mantendo os campos extras do contrato 7.1."""
    script_path = filter_script_path or DEFAULT_FILTER_SCRIPT
    if not script_path.exists():
        raise FileNotFoundError(
            f"Script obrigatório não encontrado: {script_path}. "
            "Adicione `filtro_blocos.py` em `backend/scripts/` antes de executar a Fase F2c."
        )

    kept_blocks_path.parent.mkdir(parents=True, exist_ok=True)
    dropped_blocks_path.parent.mkdir(parents=True, exist_ok=True)

    original_blocks = read_blocks_jsonl(input_blocks_path)
    order_by_id: dict[str, int] = {b.block_id: idx for idx, b in enumerate(original_blocks)}
    by_id: dict[str, BlockRecord] = {b.block_id: b for b in original_blocks}
    by_key: dict[tuple[str, int, str, str], BlockRecord] = {
        (b.doc, b.page, b.type, b.text.strip()): b for b in original_blocks
    }

    with tempfile.TemporaryDirectory(dir=kept_blocks_path.parent) as tmp_dir:
        tmp_out = Path(tmp_dir)
        cmd = [
            sys.executable,
            str(script_path),
            str(input_blocks_path),
            "--out",
            str(tmp_out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Falha ao executar {script_path.name} (código {proc.returncode}): "
                f"{proc.stderr.strip()}"
            )

        raw_kept = _read_raw_jsonl(tmp_out / "blocks_kept.jsonl")
        raw_dropped = _read_raw_jsonl(tmp_out / "blocks_dropped.jsonl")

    final_kept_raw: list[dict[str, object]] = list(raw_kept)
    final_dropped: list[dict[str, object]] = []

    if keep_cross_page_duplicates:
        # Rastreia (doc, texto_normalizado) -> conjunto de páginas já mantidas
        kept_pages_by_text: dict[tuple[str, str], set[int]] = {}
        for row in raw_kept:
            key = (str(row.get("doc", "")), _norm_text_key(str(row.get("text", ""))))
            kept_pages_by_text.setdefault(key, set()).add(int(row.get("page", 1)))

        for row in raw_dropped:
            if row.get("drop_reason") == "duplicado":
                key = (str(row.get("doc", "")), _norm_text_key(str(row.get("text", ""))))
                page = int(row.get("page", 1))
                seen_pages = kept_pages_by_text.setdefault(key, set())
                if page not in seen_pages:
                    seen_pages.add(page)
                    restored = {k: v for k, v in row.items() if k != "drop_reason"}
                    final_kept_raw.append(restored)
                    continue
            final_dropped.append(row)
    else:
        final_dropped = raw_dropped

    enriched_kept: list[BlockRecord] = []
    for item in final_kept_raw:
        block_id = str(item.get("block_id", ""))
        original = by_id.get(block_id) if block_id else None
        if original is None:
            key = (
                str(item.get("doc", "")),
                int(item.get("page", 1)),
                str(item.get("type", "text")),
                str(item.get("text", "")).strip(),
            )
            original = by_key.get(key)
        enriched_kept.append(original if original is not None else BlockRecord(**item))

    enriched_kept.sort(key=lambda blk: order_by_id.get(blk.block_id, sys.maxsize))
    write_blocks_jsonl(enriched_kept, kept_blocks_path)

    with dropped_blocks_path.open("w", encoding="utf-8") as fh:
        for row in final_dropped:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    return enriched_kept, final_dropped
