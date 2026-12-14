import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pymupdf

MIXED_ORIENTATION_THRESHOLD = 0.20
INCLINED_TOLERANCE_DEG = 5


def _snap_orthogonal_angle(dir_tuple: tuple[float, float]) -> int:
    """Converte vetor direção de span PyMuPDF em ângulo discreto (0, 90, 180, 270) ou -1 se inclinado."""
    dx, dy = dir_tuple
    angle = round(math.degrees(math.atan2(-dy, dx))) % 360
    for target in (0, 90, 180, 270):
        diff = min(abs(angle - target), 360 - abs(angle - target))
        if diff <= INCLINED_TOLERANCE_DEG:
            return target
    return -1


def inspect_page_orientation(page: pymupdf.Page) -> dict[str, Any]:
    """Calcula a orientação aparente do texto usando a regra do PyMuPDF (sem rotação declarada)."""
    text_dict = page.get_text("dict")
    angle_weights: Counter[int] = Counter()
    inclined_chars = 0
    total_chars = 0

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            snapped = _snap_orthogonal_angle(line.get("dir", (1.0, 0.0)))
            chars = sum(len(span.get("text", "").strip()) for span in line.get("spans", []))
            if chars == 0:
                continue
            total_chars += chars
            if snapped == -1:
                inclined_chars += chars
            else:
                angle_weights[snapped] += chars

    declared_rotation = int(page.rotation) % 360
    if total_chars == 0:
        return {
            "declared_rotation": declared_rotation,
            "dominant_text_angle": declared_rotation,
            "apparent_orientation": 0,
            "mixed_orientation": False,
            "inclined_text": False,
            "total_chars": 0,
        }

    dominant_angle, dominant_count = angle_weights.most_common(1)[0] if angle_weights else (0, 0)
    other_orthogonal = sum(c for ang, c in angle_weights.items() if ang != dominant_angle)
    mixed = (other_orthogonal / total_chars) >= MIXED_ORIENTATION_THRESHOLD
    inclined = (inclined_chars / total_chars) >= MIXED_ORIENTATION_THRESHOLD
    apparent_orientation = (dominant_angle - declared_rotation) % 360

    return {
        "declared_rotation": declared_rotation,
        "dominant_text_angle": dominant_angle,
        "apparent_orientation": apparent_orientation,
        "mixed_orientation": mixed,
        "inclined_text": inclined,
        "total_chars": total_chars,
    }


def extract_page_label(page: pymupdf.Page, fallback_index: int) -> str:
    """Extrai o rótulo impresso da página via /PageLabels ou número isolado no rodapé/topo."""
    label = ""
    try:
        label = (page.get_label() or "").strip()
    except Exception:
        label = ""
    if label:
        return label

    text = page.get_text("text") or ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for candidate in (lines[-1:] + lines[:1]):
        if re.fullmatch(r"\d{1,4}", candidate):
            return candidate
    return str(fallback_index)


def normalize_pdf_orientation(
    input_pdf: Path,
    output_pdf: Path,
    doc_id: str,
) -> dict[str, Any]:
    """Normaliza páginas rotacionadas uniformemente para horizontal e gera mapa de rotação."""
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    document = pymupdf.open(input_pdf)
    pages_report: list[dict[str, Any]] = []
    needs_manual_review: list[dict[str, Any]] = []

    try:
        for index, page in enumerate(document, start=1):
            info = inspect_page_orientation(page)
            flags: list[str] = []
            rotation_applied = 0
            page_label = extract_page_label(page, index)

            if info["mixed_orientation"]:
                flags.append("ORIENTACAO_MISTA")
            if info["inclined_text"]:
                flags.append("TEXTO_INCLINADO")
            if info["declared_rotation"] in (90, 270):
                flags.append(f"ROTATE_DECLARADO_{info['declared_rotation']}")

            if not info["mixed_orientation"] and not info["inclined_text"] and info["total_chars"] > 0:
                target_rotation = info["dominant_text_angle"] % 360
                if target_rotation != info["declared_rotation"]:
                    page.set_rotation(target_rotation)
                    rotation_applied = (target_rotation - info["declared_rotation"]) % 360
            elif flags:
                needs_manual_review.append(
                    {
                        "doc": doc_id,
                        "page": index,
                        "page_label": page_label,
                        "flags": flags,
                    }
                )

            after_info = inspect_page_orientation(page)
            pages_report.append(
                {
                    "doc": doc_id,
                    "page": index,
                    "page_label": page_label,
                    "declared_rotation_before": info["declared_rotation"],
                    "apparent_orientation_before": info["apparent_orientation"],
                    "rotation_applied": rotation_applied,
                    "apparent_orientation_after": after_info["apparent_orientation"],
                    "flags": flags,
                }
            )

        document.save(output_pdf)
    finally:
        document.close()

    return {
        "doc": doc_id,
        "input_pdf": str(input_pdf),
        "output_pdf": str(output_pdf),
        "total_pages": len(pages_report),
        "pages": pages_report,
        "needs_manual_review": needs_manual_review,
    }


def save_rotation_map(rotation_maps: list[dict[str, Any]], output_path: Path) -> Path:
    """Persiste o mapa consolidado `rotation_map.json`."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {item["doc"]: item for item in rotation_maps}
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def load_rotation_lookup(rotation_map_path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    """Carrega lookup rápido `(doc_id, page) -> metadados de rotação`."""
    if not rotation_map_path.exists():
        return {}
    raw: dict[str, Any] = json.loads(rotation_map_path.read_text(encoding="utf-8"))
    lookup: dict[tuple[str, int], dict[str, Any]] = {}
    for doc_id, doc_info in raw.items():
        for page_info in doc_info.get("pages", []):
            lookup[(doc_id, int(page_info["page"]))] = page_info
    return lookup
