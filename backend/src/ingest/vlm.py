import base64
import hashlib
import json
import logging
import time
from collections.abc import Callable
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


class VlmCaller(Protocol):
    """Interface abstrata para chamadas multimodais ao VLM (facilita mocks em testes)."""

    def generate_json(
        self,
        provider: str,
        model: str,
        prompt_text: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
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
    ) -> str:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        if provider == "gemini":
            api_key = self.settings.google_api_key
            if not api_key:
                raise RuntimeError("GOOGLE_API_KEY não configurada para o provedor Gemini.")
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                f"?key={api_key}"
            )
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt_text},
                            {"inline_data": {"mime_type": mime_type, "data": b64}},
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": 0.0,
                    "response_mime_type": "application/json",
                },
            }
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Resposta vazia do Gemini: {data}")
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(part.get("text", "") for part in parts)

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
    ) -> dict[str, Any]:
        prompt_text, prompt_version = self._load_prompt(prompt_filename)
        primary_provider, primary_model = self._provider_chain()[0]
        cache_id = self._cache_key(image_bytes, prompt_version, primary_provider, primary_model)
        cache_file = self.cache_dir / f"{cache_id}.json"

        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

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
                    )
                    parsed = json.loads(_strip_markdown_fences(raw))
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
        classify_payload = self._call_with_cache_and_failover(raw_bytes, "vlm_classify_v1.md")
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
            table_payload = self._call_with_cache_and_failover(oriented_bytes, "vlm_table_v1.md")
            table_res = VlmTableResult(**table_payload)
            updated.type = "table"
            updated.caption = table_res.caption or updated.caption
            updated.table_markdown = table_res.table_markdown
            updated.source_note = table_res.source_note or updated.source_note
            updated.text = updated.caption or updated.text or "Tabela transcrita via VLM"
            updated.vlm_confidence = table_res.confidence
            return updated

        if classified.category == "fluxograma":
            flow_payload = self._call_with_cache_and_failover(oriented_bytes, "vlm_flowchart_v1.md")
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
