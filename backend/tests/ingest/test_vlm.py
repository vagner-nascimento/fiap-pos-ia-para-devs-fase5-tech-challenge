import json
from pathlib import Path

from PIL import Image

from infra.rag.config import RagSettings
from ingest.schemas import BlockRecord
from ingest.vlm import RateLimiter, VlmProcessor


class _FakeVlmCaller:
    def __init__(self, fail_first_gemini: bool = False) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail_first_gemini = fail_first_gemini
        self._failed_once = False

    def generate_json(self, provider: str, model: str, prompt_text: str, image_bytes: bytes, mime_type: str = "image/png") -> str:
        self.calls.append((provider, model))
        if self.fail_first_gemini and provider == "gemini":
            raise RuntimeError("429 Too Many Requests")

        if "orientation_deg" in prompt_text:
            return json.dumps(
                {
                    "category": "fluxograma",
                    "orientation_deg": 90,
                    "confidence": 0.96,
                    "reason": "Fluxograma rotacionado 90 graus",
                }
            )
        return json.dumps(
            {
                "caption": "Fluxograma de crise hipertensiva",
                "flow_mermaid": "flowchart TD\nA[PA>=160/110] --> B[Sulfato Mg]",
                "flow_steps": ["Se PA >= 160/110 -> então iniciar manejo imediato"],
                "description": "Manejo inicial da crise hipertensiva grave.",
                "confidence": 0.94,
            }
        )


def test_vlm_rotates_image_caches_calls_and_triggers_failover(tmp_path: Path):
    images_root = tmp_path / "diagnostico"
    images_root.mkdir(parents=True)
    img_path = images_root / "fig_rot.png"
    # Imagem retangular 40x20 para verificar rotação de 90° -> 20x40
    Image.new("RGB", (40, 20), color="white").save(img_path)

    settings = RagSettings(
        rag_data_dir=tmp_path,
        rag_images_dir=images_root,
        vlm_provider="gemini",
        vlm_model="gemini-2.5-flash",
        llm_fallback_providers="openrouter",
        vlm_max_rpm=6000,
    )
    caller = _FakeVlmCaller(fail_first_gemini=True)
    processor = VlmProcessor(
        settings=settings,
        caller=caller,
        cache_dir=tmp_path / "cache",
        rate_limiter=RateLimiter(max_rpm=6000, sleep_fn=lambda _: None),
    )

    blk = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="fig_01",
        page=50,
        page_label="48",
        type="figure",
        image_path="fig_rot.png",
    )

    out1 = processor.process_figure_block(blk, images_root)
    assert out1 is not None
    assert out1.extraction_method == "vlm"
    assert out1.reviewed is False
    assert out1.rotation_applied == 90
    assert out1.flow_mermaid is not None
    rotated_img = images_root / (out1.image_path or "")
    with Image.open(rotated_img) as im:
        assert im.size == (20, 40)

    calls_after_first = len(caller.calls)
    # Failover foi acionado (chamou gemini 2x e caiu para openrouter)
    assert any(provider == "openrouter" for provider, _ in caller.calls)

    # Segunda execução na mesma imagem deve usar cache sem novas chamadas
    out2 = processor.process_figure_block(blk, images_root)
    assert out2 is not None
    assert len(caller.calls) == calls_after_first
