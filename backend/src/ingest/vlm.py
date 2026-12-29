import argparse
import base64
import csv
import hashlib
import html
import json
import logging
import os
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
from PIL import Image

from infra.rag.config import RagSettings, get_rag_settings
from ingest.schemas import (
    BlockRecord,
    VlmClassifyResult,
    VlmFlowchartResult,
    VlmTableResult,
)

logger = logging.getLogger(__name__)
PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
CACHE_READ_FALLBACK_MODELS: tuple[str, ...] = ("gemini-3.5-flash",)
_rapidocr_instance: Any = None

GEMINI_CLASSIFY_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "category": {
            "type": "STRING",
            "enum": ["fluxograma", "tabela", "decorativa", "outra"],
        },
        "orientation_deg": {"type": "INTEGER"},
        "confidence": {"type": "NUMBER"},
        "reason": {"type": "STRING"},
    },
    "required": ["category", "orientation_deg", "confidence", "reason"],
}

GEMINI_TABLE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "caption": {"type": "STRING", "nullable": True},
        "table_markdown": {"type": "STRING"},
        "source_note": {"type": "STRING", "nullable": True},
        "confidence": {"type": "NUMBER"},
    },
    "required": ["table_markdown", "confidence"],
}

GEMINI_FLOWCHART_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "caption": {"type": "STRING", "nullable": True},
        "flow_mermaid": {"type": "STRING"},
        "flow_steps": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
        "description": {"type": "STRING"},
        "confidence": {"type": "NUMBER"},
    },
    "required": ["flow_mermaid", "flow_steps", "description", "confidence"],
}


@dataclass(frozen=True)
class ImagePrefilterConfig:
    """Parâmetros do pré-filtro local (custo zero) antes de acionar o VLM."""

    min_side_px: int = 120
    max_aspect_ratio: float = 5.0
    min_laplacian_var: float = 50.0
    max_hash_occurrences: int = 2
    min_ocr_chars: int = 15
    enable_ocr_check: bool = True
    skip_diagnostic_kinds: tuple[str, ...] = (
        "imagem_com_texto_sobreposto",
        "decorativa_provavel",
    )


@dataclass
class ImagePrefilterDecision:
    """Resultado auditável da triagem local de uma imagem candidata."""

    block_id: str
    image_path: str
    keep: bool
    reason: str
    sha256: str = ""
    width: int = 0
    height: int = 0
    aspect_ratio: float = 0.0
    laplacian_var: float = 0.0
    ocr_chars: int | None = None


def _get_rapidocr() -> Any:
    global _rapidocr_instance
    if _rapidocr_instance is None:
        from rapidocr import RapidOCR

        _rapidocr_instance = RapidOCR()
    return _rapidocr_instance


def compute_laplacian_variance(image_path: Path) -> tuple[int, int, float]:
    """Retorna `(width, height, laplacian_variance)` em escala de cinza."""
    import cv2

    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        with Image.open(image_path) as img:
            width, height = img.size
        return width, height, 0.0
    height, width = gray.shape[:2]
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    return int(width), int(height), lap_var


def count_ocr_chars_rapidocr(image_path: Path) -> int:
    """Conta caracteres alfanuméricos detectados localmente via RapidOCR (CPU)."""
    ocr = _get_rapidocr()
    result = ocr(str(image_path))
    txts = getattr(result, "txts", None)
    if txts is None and isinstance(result, tuple) and result:
        raw_items = result[0] or []
        txts = [item[1] for item in raw_items if isinstance(item, (list, tuple)) and len(item) >= 2]
    if not txts:
        return 0
    joined = "".join(str(t) for t in txts)
    return sum(1 for ch in joined if ch.isalnum())


def load_image_report_kinds(image_report_csv: Path | None) -> dict[str, str]:
    """Lê `image_report.csv` (F0) mapeando nome de arquivo -> `kind`."""
    if not image_report_csv or not image_report_csv.exists():
        return {}
    mapping: dict[str, str] = {}
    with image_report_csv.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            file_val = (row.get("file") or "").strip()
            kind = (row.get("kind") or "").strip()
            if file_val and kind:
                mapping[Path(file_val).name] = kind
    return mapping


def prefilter_figure_blocks(
    blocks: list[BlockRecord],
    images_root: Path,
    config: ImagePrefilterConfig | None = None,
    image_report_csv: Path | None = None,
    ocr_char_counter: Callable[[Path], int] | None = None,
) -> tuple[list[BlockRecord], list[ImagePrefilterDecision]]:
    """Aplica pré-filtro local (metadados, hash, dimensões, Laplaciano e RapidOCR) em figuras."""
    cfg = config or ImagePrefilterConfig()
    kind_by_name = load_image_report_kinds(image_report_csv)
    ocr_fn = ocr_char_counter or count_ocr_chars_rapidocr

    figure_entries: list[tuple[BlockRecord, str, Path, str]] = []
    hash_counts: Counter[str] = Counter()

    for blk in blocks:
        if blk.type != "figure":
            continue
        rel_path = blk.image_path or (blk.image_paths[0] if blk.image_paths else None)
        if not rel_path:
            continue
        abs_path = images_root / rel_path
        sha = hashlib.sha256(abs_path.read_bytes()).hexdigest() if abs_path.exists() else ""
        if sha:
            hash_counts[sha] += 1
        figure_entries.append((blk, rel_path, abs_path, sha))

    kept_blocks: list[BlockRecord] = []
    decisions: list[ImagePrefilterDecision] = []
    seen_hashes: set[str] = set()

    for blk, rel_path, abs_path, sha in figure_entries:
        if not abs_path.exists():
            decisions.append(
                ImagePrefilterDecision(
                    block_id=blk.block_id,
                    image_path=rel_path,
                    keep=False,
                    reason="missing_image",
                )
            )
            continue

        diag_kind = kind_by_name.get(abs_path.name)
        if diag_kind and diag_kind in cfg.skip_diagnostic_kinds:
            decisions.append(
                ImagePrefilterDecision(
                    block_id=blk.block_id,
                    image_path=rel_path,
                    keep=False,
                    reason=f"diagnostic_kind:{diag_kind}",
                    sha256=sha,
                )
            )
            continue

        if hash_counts[sha] > cfg.max_hash_occurrences:
            decisions.append(
                ImagePrefilterDecision(
                    block_id=blk.block_id,
                    image_path=rel_path,
                    keep=False,
                    reason=f"repeated_decorative_hash:{hash_counts[sha]}x",
                    sha256=sha,
                )
            )
            continue

        if sha in seen_hashes:
            decisions.append(
                ImagePrefilterDecision(
                    block_id=blk.block_id,
                    image_path=rel_path,
                    keep=False,
                    reason="duplicate_hash",
                    sha256=sha,
                )
            )
            continue
        seen_hashes.add(sha)

        width, height, lap_var = compute_laplacian_variance(abs_path)
        aspect = round(max(width / max(height, 1), height / max(width, 1)), 2)

        if min(width, height) < cfg.min_side_px or aspect > cfg.max_aspect_ratio:
            decisions.append(
                ImagePrefilterDecision(
                    block_id=blk.block_id,
                    image_path=rel_path,
                    keep=False,
                    reason="dimensions_or_aspect",
                    sha256=sha,
                    width=width,
                    height=height,
                    aspect_ratio=aspect,
                    laplacian_var=round(lap_var, 2),
                )
            )
            continue

        if lap_var < cfg.min_laplacian_var:
            decisions.append(
                ImagePrefilterDecision(
                    block_id=blk.block_id,
                    image_path=rel_path,
                    keep=False,
                    reason="blurry_low_edge",
                    sha256=sha,
                    width=width,
                    height=height,
                    aspect_ratio=aspect,
                    laplacian_var=round(lap_var, 2),
                )
            )
            continue

        ocr_chars: int | None = None
        if cfg.enable_ocr_check:
            ocr_chars = ocr_fn(abs_path)
            if ocr_chars < cfg.min_ocr_chars:
                decisions.append(
                    ImagePrefilterDecision(
                        block_id=blk.block_id,
                        image_path=rel_path,
                        keep=False,
                        reason="insufficient_ocr_text",
                        sha256=sha,
                        width=width,
                        height=height,
                        aspect_ratio=aspect,
                        laplacian_var=round(lap_var, 2),
                        ocr_chars=ocr_chars,
                    )
                )
                continue

        decisions.append(
            ImagePrefilterDecision(
                block_id=blk.block_id,
                image_path=rel_path,
                keep=True,
                reason="approved_for_vlm",
                sha256=sha,
                width=width,
                height=height,
                aspect_ratio=aspect,
                laplacian_var=round(lap_var, 2),
                ocr_chars=ocr_chars,
            )
        )
        kept_blocks.append(blk)

    return kept_blocks, decisions


def export_vlm_triage_report(
    decisions: list[ImagePrefilterDecision],
    images_root: Path,
    output_dir: Path,
) -> tuple[Path, Path]:
    """Gera relatório JSON e galeria HTML visual para auditoria pré-VLM (`--vlm-dry-run`)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    kept = [d for d in decisions if d.keep]
    dropped = [d for d in decisions if not d.keep]
    reason_counts = dict(Counter(d.reason for d in dropped))

    report_path = output_dir / "vlm_triage_report.json"
    payload = {
        "total_images": len(decisions),
        "approved_for_vlm": len(kept),
        "dropped_locally": len(dropped),
        "dropped_by_reason": reason_counts,
        "approved": [asdict(d) for d in kept],
        "dropped": [asdict(d) for d in dropped],
    }
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _card(d: ImagePrefilterDecision, border: str) -> str:
        rel_src = os.path.relpath(
            (images_root / d.image_path).resolve(),
            output_dir.resolve(),
        ).replace(os.sep, "/")
        img_src = html.escape(rel_src)
        meta = (
            f"{d.width}x{d.height}px | aspect={d.aspect_ratio} | "
            f"lap={d.laplacian_var} | ocr_chars={d.ocr_chars if d.ocr_chars is not None else '-'}"
        )
        return (
            f"<figure style='border:2px solid {border};padding:10px;border-radius:8px;margin:0;background:#fff;'>"
            f"<img src='{img_src}' alt='{html.escape(d.block_id)}' "
            f"style='max-width:100%;max-height:240px;object-fit:contain;display:block;margin:0 auto 8px;'>"
            f"<figcaption style='font-size:12px;'><strong>{html.escape(d.block_id)}</strong><br>"
            f"<code>{html.escape(d.reason)}</code><br>{html.escape(meta)}</figcaption></figure>"
        )

    kept_cards = "\n".join(_card(d, "#16a34a") for d in kept) or "<p>Nenhuma imagem aprovada.</p>"
    dropped_cards = "\n".join(_card(d, "#dc2626") for d in dropped) or "<p>Nenhuma imagem descartada.</p>"
    summary_items = "".join(
        f"<li><code>{html.escape(k)}</code>: {v}</li>" for k, v in sorted(reason_counts.items())
    )

    gallery_html = (
        "<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
        "<title>Triagem Pré-VLM — Guardiã AI</title></head>"
        "<body style='font-family:sans-serif;max-width:1400px;margin:auto;padding:24px;background:#f8fafc;'>"
        "<h1>Triagem Local Pré-VLM (Custo $0)</h1>"
        f"<p>Total avaliadas: <strong>{len(decisions)}</strong> | "
        f"Aprovadas para VLM: <strong style='color:#16a34a;'>{len(kept)}</strong> | "
        f"Descartadas localmente: <strong style='color:#dc2626;'>{len(dropped)}</strong></p>"
        f"<ul>{summary_items}</ul>"
        "<h2>Aprovadas para envio ao VLM</h2>"
        "<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;'>"
        f"{kept_cards}</div>"
        "<h2>Descartadas pelo pré-filtro local</h2>"
        "<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;'>"
        f"{dropped_cards}</div></body></html>"
    )
    gallery_path = output_dir / "vlm_triage_gallery.html"
    gallery_path.write_text(gallery_html, encoding="utf-8")
    return report_path, gallery_path


class VlmCaller(Protocol):
    """Interface abstrata para chamadas multimodais ao VLM (facilita mocks em testes)."""

    def generate_json(
        self,
        provider: str,
        model: str,
        prompt_text: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        """Envia imagem + prompt e retorna string JSON bruta."""


class HttpVlmCaller:
    """Cliente HTTP multimodal compatível com Gemini (AI Studio) e APIs OpenAI-compat."""

    def __init__(self, settings: RagSettings, timeout_seconds: float = 60.0) -> None:
        self.settings = settings
        self.timeout_seconds = timeout_seconds

    def generate_json(
        self,
        provider: str,
        model: str,
        prompt_text: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        if provider == "gemini":
            api_key = self.settings.google_api_key
            if not api_key:
                raise RuntimeError("GOOGLE_API_KEY não configurada para o provedor Gemini.")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"x-goog-api-key": api_key}
            generation_config: dict[str, Any] = {
                "temperature": 0.0,
                "response_mime_type": "application/json",
            }
            if response_schema is not None:
                generation_config["response_schema"] = response_schema
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt_text},
                            {"inline_data": {"mime_type": mime_type, "data": b64}},
                        ]
                    }
                ],
                "generationConfig": generation_config,
            }
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Resposta vazia do Gemini: {data}")
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(
                part.get("text", "") for part in parts if part.get("thought") is not True
            )

        if provider in ("openai_compat", "openrouter"):
            api_key = self.settings.openai_api_key
            if not api_key:
                raise RuntimeError(f"OPENAI_API_KEY não configurada para {provider}.")
            base_url = (
                self.settings.openai_base_url.rstrip("/")
                if self.settings.openai_base_url
                else "https://openrouter.ai/api/v1"
                if provider == "openrouter"
                else "https://api.openai.com/v1"
            )
            headers = {"Authorization": f"Bearer {api_key}"}
            payload = {
                "model": model,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt_text},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                            },
                        ],
                    }
                ],
            }
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            return data["choices"][0]["message"]["content"]

        raise ValueError(f"Provedor VLM não suportado para visão: {provider}")


class RateLimiter:
    """Limitador simples de requisições por minuto para planos gratuitos."""

    def __init__(
        self,
        max_rpm: int,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.min_interval = 60.0 / max(1, max_rpm)
        self.sleep_fn = sleep_fn
        self.clock_fn = clock_fn
        self._last_call: float | None = None

    def acquire(self) -> None:
        now = self.clock_fn()
        if self._last_call is not None:
            elapsed = now - self._last_call
            if elapsed < self.min_interval:
                self.sleep_fn(self.min_interval - elapsed)
        self._last_call = self.clock_fn()


def _strip_markdown_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def rotate_image_if_needed(image_path: Path, orientation_deg: int, output_path: Path | None = None) -> Path:
    """Rotaciona recorte no sentido horário conforme `orientation_deg` informado pelo VLM."""
    if orientation_deg % 360 == 0:
        return image_path
    target = output_path or image_path.with_name(f"{image_path.stem}_rot{orientation_deg}{image_path.suffix}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(image_path) as img:
        rotated = img.rotate(-(orientation_deg % 360), expand=True)
        rotated.save(target)
    return target


class VlmProcessor:
    """Processador VLM de 2 chamadas com cache determinístico, rate limit e failover."""

    def __init__(
        self,
        settings: RagSettings | None = None,
        caller: VlmCaller | None = None,
        cache_dir: Path | None = None,
        prompts_dir: Path | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.settings = settings or get_rag_settings()
        self.caller = caller or HttpVlmCaller(self.settings)
        self.cache_dir = cache_dir or (self.settings.rag_data_dir / "cache" / "vlm")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.prompts_dir = prompts_dir or PROMPTS_DIR
        self.rate_limiter = rate_limiter or RateLimiter(self.settings.vlm_max_rpm)

    def _load_prompt(self, filename: str) -> tuple[str, str]:
        path = self.prompts_dir / filename
        text = path.read_text(encoding="utf-8")
        prompt_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        return text, f"{filename}:{prompt_hash}"

    def _cache_key(
        self,
        image_bytes: bytes,
        prompt_version: str,
        provider: str,
        model: str,
    ) -> str:
        digest = hashlib.sha256()
        digest.update(image_bytes)
        digest.update(prompt_version.encode("utf-8"))
        digest.update(provider.encode("utf-8"))
        digest.update(model.encode("utf-8"))
        return digest.hexdigest()

    def _provider_chain(self) -> list[tuple[str, str]]:
        chain = [(self.settings.vlm_provider, self.settings.vlm_model)]
        for fb in self.settings.fallback_provider_list:
            if fb in ("openai_compat", "openrouter") and fb != self.settings.vlm_provider:
                chain.append((fb, self.settings.vlm_model))
        return chain

    def _call_with_cache_and_failover(
        self,
        image_bytes: bytes,
        prompt_filename: str,
        response_schema: dict[str, Any] | None = None,
        response_model: type[Any] | None = None,
    ) -> dict[str, Any]:
        prompt_text, prompt_version = self._load_prompt(prompt_filename)
        primary_provider, primary_model = self._provider_chain()[0]
        cache_id = self._cache_key(image_bytes, prompt_version, primary_provider, primary_model)
        cache_file = self.cache_dir / f"{cache_id}.json"

        candidate_models = [primary_model]
        if primary_provider == "gemini":
            candidate_models.extend(
                m for m in CACHE_READ_FALLBACK_MODELS if m != primary_model
            )

        for cand_model in candidate_models:
            cand_id = self._cache_key(image_bytes, prompt_version, primary_provider, cand_model)
            cand_file = self.cache_dir / f"{cand_id}.json"
            if not cand_file.exists():
                continue
            try:
                cached = json.loads(cand_file.read_text(encoding="utf-8"))
                if response_model is not None:
                    cached = response_model(**cached).model_dump()
                if cand_model != primary_model:
                    logger.info(
                        "Cache reaproveitado de %s/%s para %s/%s (%s).",
                        primary_provider,
                        cand_model,
                        primary_provider,
                        primary_model,
                        prompt_filename,
                    )
                return cached
            except Exception as exc:
                logger.warning("Cache inválido ignorado (%s): %s", cand_file.name, exc)

        last_error: Exception | None = None
        for provider, model in self._provider_chain():
            for attempt in range(2):
                try:
                    self.rate_limiter.acquire()
                    raw = self.caller.generate_json(
                        provider=provider,
                        model=model,
                        prompt_text=prompt_text,
                        image_bytes=image_bytes,
                        response_schema=response_schema,
                    )
                    parsed = json.loads(_strip_markdown_fences(raw))
                    if response_model is not None:
                        parsed = response_model(**parsed).model_dump()
                    cache_file.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
                    return parsed
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "Falha VLM (%s/%s, tentativa %d): %s",
                        provider,
                        model,
                        attempt + 1,
                        exc,
                    )
        raise RuntimeError(f"Todos os provedores VLM falharam: {last_error}")

    def process_figure_block(self, block: BlockRecord, images_root: Path) -> BlockRecord | None:
        """Executa Chamada 1 (classificação/orientação) e Chamada 2 (transcrição/fluxograma)."""
        rel_path = block.image_path or (block.image_paths[0] if block.image_paths else None)
        if not rel_path:
            return None
        abs_img_path = images_root / rel_path
        if not abs_img_path.exists():
            logger.warning("Imagem ausente para bloco %s: %s", block.block_id, abs_img_path)
            return None

        raw_bytes = abs_img_path.read_bytes()
        classify_payload = self._call_with_cache_and_failover(
            raw_bytes,
            "vlm_classify_v1.md",
            response_schema=GEMINI_CLASSIFY_SCHEMA,
            response_model=VlmClassifyResult,
        )
        classified = VlmClassifyResult(**classify_payload)

        if classified.category == "decorativa":
            logger.info("Bloco %s classificado como decorativo; descartado do índice.", block.block_id)
            return None

        oriented_path = rotate_image_if_needed(abs_img_path, classified.orientation_deg)
        oriented_rel = str(oriented_path.relative_to(images_root))
        oriented_bytes = oriented_path.read_bytes()

        updated = block.model_copy(deep=True)
        updated.extraction_method = "vlm"
        updated.rotation_applied = (updated.rotation_applied + classified.orientation_deg) % 360
        updated.image_path = oriented_rel
        updated.image_paths = [oriented_rel]
        updated.reviewed = False

        if classified.category == "tabela":
            table_payload = self._call_with_cache_and_failover(
                oriented_bytes,
                "vlm_table_v1.md",
                response_schema=GEMINI_TABLE_SCHEMA,
                response_model=VlmTableResult,
            )
            table_res = VlmTableResult(**table_payload)
            updated.type = "table"
            updated.caption = table_res.caption or updated.caption
            updated.table_markdown = table_res.table_markdown
            updated.source_note = table_res.source_note or updated.source_note
            updated.text = updated.caption or updated.text or "Tabela transcrita via VLM"
            updated.vlm_confidence = table_res.confidence
            return updated

        if classified.category == "fluxograma":
            flow_payload = self._call_with_cache_and_failover(
                oriented_bytes,
                "vlm_flowchart_v1.md",
                response_schema=GEMINI_FLOWCHART_SCHEMA,
                response_model=VlmFlowchartResult,
            )
            flow_res = VlmFlowchartResult(**flow_payload)
            updated.type = "figure"
            updated.caption = flow_res.caption or updated.caption
            updated.flow_mermaid = flow_res.flow_mermaid
            updated.flow_steps = flow_res.flow_steps
            updated.description = flow_res.description
            updated.text = updated.caption or flow_res.description
            updated.vlm_confidence = flow_res.confidence
            return updated

        # Categoria 'outra': preserva como figura descritiva com revisão obrigatória
        updated.type = "figure"
        updated.description = classified.reason
        updated.vlm_confidence = classified.confidence
        return updated

    def process_figure_blocks(
        self,
        blocks: list[BlockRecord],
        images_root: Path,
        dry_run: bool = False,
        prefilter_config: ImagePrefilterConfig | None = None,
        image_report_csv: Path | None = None,
        triage_out_dir: Path | None = None,
        ocr_char_counter: Callable[[Path], int] | None = None,
    ) -> tuple[list[BlockRecord], list[ImagePrefilterDecision]]:
        """Aplica pré-filtro local em lote e, salvo em `dry_run`, chama o VLM nas aprovadas."""
        approved_figures, decisions = prefilter_figure_blocks(
            blocks=blocks,
            images_root=images_root,
            config=prefilter_config,
            image_report_csv=image_report_csv,
            ocr_char_counter=ocr_char_counter,
        )
        approved_ids = {blk.block_id for blk in approved_figures}
        logger.info(
            "Pré-filtro local VLM: %d/%d figura(s) aprovada(s) para envio ao VLM.",
            len(approved_figures),
            len(decisions),
        )

        if triage_out_dir is not None:
            report_path, gallery_path = export_vlm_triage_report(
                decisions=decisions,
                images_root=images_root,
                output_dir=triage_out_dir,
            )
            logger.info("Relatório de triagem VLM salvo em %s e %s", report_path, gallery_path)

        out_blocks: list[BlockRecord] = []
        failures: list[dict[str, str]] = []
        for blk in blocks:
            if blk.type != "figure" or not (blk.image_path or blk.image_paths):
                out_blocks.append(blk)
                continue
            if blk.block_id not in approved_ids:
                continue
            if dry_run:
                out_blocks.append(blk)
                continue
            try:
                processed = self.process_figure_block(blk, images_root)
            except Exception as exc:
                rel_img = blk.image_path or (blk.image_paths[0] if blk.image_paths else "")
                logger.error(
                    "Falha isolada no VLM para bloco %s (%s): %s",
                    blk.block_id,
                    rel_img,
                    exc,
                )
                failures.append(
                    {
                        "block_id": blk.block_id,
                        "image_path": rel_img,
                        "error": str(exc),
                    }
                )
                continue
            if processed is not None:
                out_blocks.append(processed)

        if failures:
            logger.warning("%d imagem(ns) falharam na etapa VLM e foram registradas.", len(failures))
            if triage_out_dir is not None:
                triage_out_dir.mkdir(parents=True, exist_ok=True)
                failures_path = triage_out_dir / "vlm_failures.json"
                failures_path.write_text(
                    json.dumps(failures, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

        return out_blocks, decisions


def triage_image_directory(
    images_dir: Path,
    output_dir: Path,
    image_report_csv: Path | None = None,
    config: ImagePrefilterConfig | None = None,
    ocr_char_counter: Callable[[Path], int] | None = None,
) -> tuple[Path, Path, list[ImagePrefilterDecision]]:
    """Executa triagem local (custo zero) diretamente sobre um diretório de imagens PNG/JPG."""
    images = sorted(
        p for p in images_dir.rglob("*") if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
    )
    synthetic_blocks = [
        BlockRecord(
            doc=p.stem.split("_p")[0] if "_p" in p.stem else "IMG",
            block_id=p.stem,
            page=1,
            page_label="1",
            type="figure",
            image_path=str(p.relative_to(images_dir)),
            image_paths=[str(p.relative_to(images_dir))],
        )
        for p in images
    ]
    _, decisions = prefilter_figure_blocks(
        blocks=synthetic_blocks,
        images_root=images_dir,
        config=config,
        image_report_csv=image_report_csv,
        ocr_char_counter=ocr_char_counter,
    )
    report_path, gallery_path = export_vlm_triage_report(
        decisions=decisions,
        images_root=images_dir,
        output_dir=output_dir,
    )
    return report_path, gallery_path, decisions


def main() -> None:
    parser = argparse.ArgumentParser(description="Triagem local pré-VLM (custo $0) em imagens extraídas.")
    parser.add_argument("--triage-dir", type=Path, required=True, help="Diretório com imagens extraídas.")
    parser.add_argument("--image-report", type=Path, default=None, help="Caminho opcional para image_report.csv.")
    parser.add_argument("--out", type=Path, default=Path("../data/review"), help="Diretório de saída do relatório.")
    parser.add_argument("--min-side-px", type=int, default=120)
    parser.add_argument("--max-aspect-ratio", type=float, default=5.0)
    parser.add_argument("--min-laplacian-var", type=float, default=50.0)
    parser.add_argument("--min-ocr-chars", type=int, default=15)
    parser.add_argument("--no-ocr", action="store_true", help="Desabilita pré-checagem de texto via RapidOCR.")
    args = parser.parse_args()

    cfg = ImagePrefilterConfig(
        min_side_px=args.min_side_px,
        max_aspect_ratio=args.max_aspect_ratio,
        min_laplacian_var=args.min_laplacian_var,
        min_ocr_chars=args.min_ocr_chars,
        enable_ocr_check=not args.no_ocr,
    )
    report_path, gallery_path, decisions = triage_image_directory(
        images_dir=args.triage_dir,
        output_dir=args.out,
        image_report_csv=args.image_report,
        config=cfg,
    )
    kept_count = sum(1 for d in decisions if d.keep)
    print(
        f"Triagem concluída: {kept_count}/{len(decisions)} imagens aprovadas para VLM.\n"
        f"Relatório: {report_path}\nGaleria: {gallery_path}"
    )


if __name__ == "__main__":
    main()
