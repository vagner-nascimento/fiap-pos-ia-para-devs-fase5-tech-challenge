import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from infra.rag.config import RagSettings
from ingest.mermaid import sanitize_flow_mermaid
from ingest.schemas import BlockRecord, VlmFlowchartResult
from ingest.vlm import (
    GEMINI_CLASSIFY_SCHEMA,
    HttpVlmCaller,
    ImagePrefilterConfig,
    RateLimiter,
    VlmProcessor,
    prefilter_figure_blocks,
)


class _FakeVlmCaller:
    def __init__(self, fail_first_gemini: bool = False) -> None:
        self.calls: list[tuple[str, str]] = []
        self.schemas: list[dict[str, Any] | None] = []
        self.fail_first_gemini = fail_first_gemini
        self._failed_once = False

    def generate_json(
        self,
        provider: str,
        model: str,
        prompt_text: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        self.calls.append((provider, model))
        self.schemas.append(response_schema)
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
        vlm_model="gemini-3.5-flash",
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


def _make_sharp_table_image(path: Path, size: tuple[int, int] = (300, 200)) -> None:
    img = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(img)
    for y in range(20, size[1], 25):
        draw.line([(10, y), (size[0] - 10, y)], fill="black", width=2)
    for x in range(20, size[0], 50):
        draw.line([(x, 10), (x, size[1] - 10)], fill="black", width=2)
    img.save(path)


def test_prefilter_rejects_noise_and_dry_run_makes_zero_vlm_calls(tmp_path: Path):
    images_root = tmp_path / "diagnostico"
    images_root.mkdir(parents=True)

    # 1. Imagem válida (nítida + OCR >= 15 chars)
    valid_path = images_root / "valid_table.png"
    _make_sharp_table_image(valid_path)

    # 2. Tira fina estilo x2831 (746x84)
    strip_path = images_root / "strip_banner.png"
    _make_sharp_table_image(strip_path, size=(746, 84))

    # 3. Borrão / imagem lisa sem bordas (Laplaciano ~ 0)
    blur_path = images_root / "blurry.png"
    Image.new("RGB", (300, 200), color=(180, 180, 180)).save(blur_path)

    # 4. Imagem nítida mas sem texto (foto/ilustração -> OCR = 0)
    no_text_path = images_root / "illustration.png"
    _make_sharp_table_image(no_text_path, size=(320, 220))

    # 5. Logo repetido 3x (> max_hash_occurrences=2)
    logo_path = images_root / "logo.png"
    _make_sharp_table_image(logo_path, size=(240, 240))

    # 6. Imagem marcada como imagem_com_texto_sobreposto no image_report.csv
    overlay_path = images_root / "overlay.png"
    _make_sharp_table_image(overlay_path, size=(310, 210))
    image_report_csv = images_root / "image_report.csv"
    image_report_csv.write_text(
        "doc,page,xref,kind,area_frac,px_w,px_h,chars_over,bbox,file\n"
        f"DOC,1,99,imagem_com_texto_sobreposto,0.1,310,210,40,[],{overlay_path}\n",
        encoding="utf-8",
    )

    blocks = [
        BlockRecord(doc="DOC", block_id="b_valid", page=10, type="figure", image_path="valid_table.png"),
        BlockRecord(doc="DOC", block_id="b_strip", page=1, type="figure", image_path="strip_banner.png"),
        BlockRecord(doc="DOC", block_id="b_blur", page=2, type="figure", image_path="blurry.png"),
        BlockRecord(doc="DOC", block_id="b_notext", page=3, type="figure", image_path="illustration.png"),
        BlockRecord(doc="DOC", block_id="b_logo1", page=4, type="figure", image_path="logo.png"),
        BlockRecord(doc="DOC", block_id="b_logo2", page=5, type="figure", image_path="logo.png"),
        BlockRecord(doc="DOC", block_id="b_logo3", page=6, type="figure", image_path="logo.png"),
        BlockRecord(doc="DOC", block_id="b_overlay", page=1, type="figure", image_path="overlay.png"),
        BlockRecord(doc="DOC", block_id="b_text", page=10, type="text", text="Texto clínico mantido"),
    ]

    def _fake_ocr(path: Path) -> int:
        return 42 if path.name == "valid_table.png" else 0

    kept_figs, decisions = prefilter_figure_blocks(
        blocks=blocks,
        images_root=images_root,
        config=ImagePrefilterConfig(min_ocr_chars=15, enable_ocr_check=True),
        image_report_csv=image_report_csv,
        ocr_char_counter=_fake_ocr,
    )
    assert [b.block_id for b in kept_figs] == ["b_valid"]

    reasons = {d.block_id: d.reason for d in decisions}
    assert reasons["b_valid"] == "approved_for_vlm"
    assert reasons["b_strip"] == "dimensions_or_aspect"
    assert reasons["b_blur"] == "blurry_low_edge"
    assert reasons["b_notext"] == "insufficient_ocr_text"
    assert reasons["b_logo1"].startswith("repeated_decorative_hash")
    assert reasons["b_overlay"] == "diagnostic_kind:imagem_com_texto_sobreposto"

    # Valida dry_run=True no VlmProcessor: 0 chamadas ao VLM + galeria HTML e JSON gerados
    caller = _FakeVlmCaller()
    processor = VlmProcessor(
        settings=RagSettings(rag_data_dir=tmp_path, rag_images_dir=images_root),
        caller=caller,
        cache_dir=tmp_path / "cache",
        rate_limiter=RateLimiter(max_rpm=6000, sleep_fn=lambda _: None),
    )
    triage_dir = tmp_path / "review"
    out_blocks, _ = processor.process_figure_blocks(
        blocks=blocks,
        images_root=images_root,
        dry_run=True,
        image_report_csv=image_report_csv,
        triage_out_dir=triage_dir,
        ocr_char_counter=_fake_ocr,
    )
    assert caller.calls == []
    assert [b.block_id for b in out_blocks] == ["b_valid", "b_text"]
    assert (triage_dir / "vlm_triage_report.json").exists()
    assert (triage_dir / "vlm_triage_gallery.html").exists()


def test_http_vlm_caller_sends_header_schema_and_ignores_thought_parts(monkeypatch):
    captured: dict[str, Any] = {}

    class _FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "raciocinio interno...", "thought": True},
                                {"text": '{"category":"tabela","orientation_deg":0,"confidence":0.95,"reason":"ok"}'},
                            ]
                        }
                    }
                ]
            }

    class _FakeHttpxClient:
        def __init__(self, timeout: float) -> None:
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url: str, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["payload"] = json
            return _FakeResponse()

    monkeypatch.setattr("ingest.vlm.httpx.Client", _FakeHttpxClient)

    caller = HttpVlmCaller(RagSettings(google_api_key="secret-test-key"))
    raw = caller.generate_json(
        provider="gemini",
        model="gemini-3.5-flash",
        prompt_text="Classifique",
        image_bytes=b"pngbytes",
        response_schema=GEMINI_CLASSIFY_SCHEMA,
    )

    assert "?key=" not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "secret-test-key"
    assert captured["payload"]["generationConfig"]["response_schema"] == GEMINI_CLASSIFY_SCHEMA
    assert json.loads(raw)["category"] == "tabela"


def test_process_figure_blocks_isolates_single_image_failure_and_preserves_cache(tmp_path: Path):
    images_root = tmp_path / "diagnostico"
    images_root.mkdir(parents=True)
    bad_img = images_root / "bad.png"
    good_img = images_root / "good.png"
    _make_sharp_table_image(bad_img, size=(300, 200))
    _make_sharp_table_image(good_img, size=(320, 220))

    class _SelectiveFailCaller(_FakeVlmCaller):
        def generate_json(
            self,
            provider: str,
            model: str,
            prompt_text: str,
            image_bytes: bytes,
            mime_type: str = "image/png",
            response_schema: dict[str, Any] | None = None,
        ) -> str:
            if image_bytes == bad_img.read_bytes():
                return "{json malformado"
            return super().generate_json(
                provider=provider,
                model=model,
                prompt_text=prompt_text,
                image_bytes=image_bytes,
                mime_type=mime_type,
                response_schema=response_schema,
            )

    blocks = [
        BlockRecord(doc="DOC", block_id="fig_bad", page=1, type="figure", image_path="bad.png"),
        BlockRecord(doc="DOC", block_id="fig_good", page=2, type="figure", image_path="good.png"),
        BlockRecord(doc="DOC", block_id="txt_1", page=2, type="text", text="Texto clínico mantido"),
    ]
    triage_dir = tmp_path / "review"
    cache_dir = tmp_path / "cache"
    caller = _SelectiveFailCaller()
    processor = VlmProcessor(
        settings=RagSettings(
            rag_data_dir=tmp_path,
            rag_images_dir=images_root,
            vlm_provider="gemini",
            vlm_model="gemini-3.5-flash",
            llm_fallback_providers="",
        ),
        caller=caller,
        cache_dir=cache_dir,
        rate_limiter=RateLimiter(max_rpm=6000, sleep_fn=lambda _: None),
    )

    out_blocks, _ = processor.process_figure_blocks(
        blocks=blocks,
        images_root=images_root,
        prefilter_config=ImagePrefilterConfig(enable_ocr_check=False),
        triage_out_dir=triage_dir,
    )

    assert [b.block_id for b in out_blocks] == ["fig_good", "txt_1"]
    assert any(cache_dir.glob("*.json"))
    failures_file = triage_dir / "vlm_failures.json"
    assert failures_file.exists()
    failures = json.loads(failures_file.read_text(encoding="utf-8"))
    assert len(failures) == 1
    assert failures[0]["block_id"] == "fig_bad"


def test_vlm_reuses_valid_cache_from_gemini_3_5_flash_when_running_lite(tmp_path: Path):
    images_root = tmp_path / "diagnostico"
    images_root.mkdir(parents=True)
    img_path = images_root / "cached_flow.png"
    _make_sharp_table_image(img_path, size=(280, 180))

    cache_dir = tmp_path / "cache"
    blk = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="fig_cached",
        page=12,
        page_label="10",
        type="figure",
        image_path="cached_flow.png",
    )

    # 1. Popula cache com gemini-3.5-flash
    flash_caller = _FakeVlmCaller()
    flash_proc = VlmProcessor(
        settings=RagSettings(
            rag_data_dir=tmp_path,
            rag_images_dir=images_root,
            vlm_provider="gemini",
            vlm_model="gemini-3.5-flash",
            llm_fallback_providers="",
        ),
        caller=flash_caller,
        cache_dir=cache_dir,
        rate_limiter=RateLimiter(max_rpm=6000, sleep_fn=lambda _: None),
    )
    first_out = flash_proc.process_figure_block(blk, images_root)
    assert first_out is not None
    assert len(flash_caller.calls) == 2

    # 2. Executa com gemini-3.5-flash-lite -> deve reaproveitar cache com 0 chamadas à API
    lite_caller = _FakeVlmCaller()
    lite_proc = VlmProcessor(
        settings=RagSettings(
            rag_data_dir=tmp_path,
            rag_images_dir=images_root,
            vlm_provider="gemini",
            vlm_model="gemini-3.5-flash-lite",
            llm_fallback_providers="",
        ),
        caller=lite_caller,
        cache_dir=cache_dir,
        rate_limiter=RateLimiter(max_rpm=6000, sleep_fn=lambda _: None),
    )
    reused_out = lite_proc.process_figure_block(blk, images_root)
    assert reused_out is not None
    assert reused_out.flow_mermaid == first_out.flow_mermaid
    assert lite_caller.calls == []


def test_sanitize_flow_mermaid_quotes_labels_handles_multiline_and_is_idempotent():
    raw = (
        "```mermaid\n"
        "flowchart TD\n"
        "    A[Hb entre 8,0 e 10,9 g/dL] --> B[VCM < 80 fL (microcítica)]\n"
        "    B --> C3[>15 anos (50-69 kg)]\n"
        "    B --> C1[IgG (-) e IgM (-)]\n"
        "    C1 --> D{Dosagem de Hb:\n"
        "primeira consulta}\n"
        "    D -->|Hb > 8 e <\n"
        "11mg/dl| G[Anemia]\n"
        "    G --> E[- Tranquilização\\n- Seguimento]\n"
        "    E --> F[Paciente \"grave\" (UTI)]\n"
        "    C --> C1a[A / B] --> C2a[Tratar]\n"
        "```"
    )
    sanitized = sanitize_flow_mermaid(raw)
    assert sanitized == (
        "flowchart TD\n"
        '    A["Hb entre 8,0 e 10,9 g/dL"] --> B["VCM < 80 fL (microcítica)"]\n'
        '    B --> C3[">15 anos (50-69 kg)"]\n'
        '    B --> C1["IgG (-) e IgM (-)"]\n'
        '    C1 --> D{"Dosagem de Hb:<br/>primeira consulta"}\n'
        '    D -->|"Hb > 8 e < 11mg/dl"| G["Anemia"]\n'
        '    G --> E["- Tranquilização<br/>- Seguimento"]\n'
        '    E --> F["Paciente \'grave\' (UTI)"]\n'
        '    C --> C1a["A / B"] --> C2a["Tratar"]'
    )
    # Deve ser idempotente
    assert sanitize_flow_mermaid(sanitized) == sanitized


@pytest.mark.parametrize(
    "invalid_mermaid",
    [
        "",
        "   ",
        "texto sem cabecalho\nA[x] --> B[y]",
        "flowchart TD",
        "flowchart TD\n    A[Sem fechamento",
        "flowchart TD\n    A{Sem fechamento",
        "flowchart TD\n    A -->|sem fechamento B[y]",
    ],
)
def test_vlm_flowchart_result_rejects_invalid_mermaid(invalid_mermaid: str):
    with pytest.raises(ValidationError):
        VlmFlowchartResult(
            caption="Teste",
            flow_mermaid=invalid_mermaid,
            flow_steps=["Se X -> então Y"],
            description="Descrição de teste.",
            confidence=0.9,
        )


def test_vlm_retries_on_invalid_mermaid_and_caches_sanitized_output(tmp_path: Path):
    images_root = tmp_path / "diagnostico"
    images_root.mkdir(parents=True)
    img_path = images_root / "retry_flow.png"
    _make_sharp_table_image(img_path, size=(280, 180))

    class _RetryFlowCaller:
        def __init__(self) -> None:
            self.flow_attempts = 0

        def generate_json(
            self,
            provider: str,
            model: str,
            prompt_text: str,
            image_bytes: bytes,
            mime_type: str = "image/png",
            response_schema: dict[str, Any] | None = None,
        ) -> str:
            if "orientation_deg" in prompt_text:
                return json.dumps(
                    {
                        "category": "fluxograma",
                        "orientation_deg": 0,
                        "confidence": 0.95,
                        "reason": "Fluxograma",
                    }
                )
            self.flow_attempts += 1
            if self.flow_attempts == 1:
                return json.dumps(
                    {
                        "caption": "Fluxograma inválido",
                        "flow_mermaid": "texto sem flowchart",
                        "flow_steps": ["Se X -> então Y"],
                        "description": "Tentativa inválida.",
                        "confidence": 0.8,
                    }
                )
            return json.dumps(
                {
                    "caption": "Fluxograma válido",
                    "flow_mermaid": "flowchart TD\n    A[Hb < 8 g/dL (grave)] -->|Sim| B[Encaminhar]",
                    "flow_steps": ["Se Hb < 8 g/dL -> então encaminhar"],
                    "description": "Tentativa válida sem aspas.",
                    "confidence": 0.93,
                }
            )

    cache_dir = tmp_path / "cache"
    caller = _RetryFlowCaller()
    processor = VlmProcessor(
        settings=RagSettings(
            rag_data_dir=tmp_path,
            rag_images_dir=images_root,
            vlm_provider="gemini",
            vlm_model="gemini-3.5-flash",
            llm_fallback_providers="",
        ),
        caller=caller,
        cache_dir=cache_dir,
        rate_limiter=RateLimiter(max_rpm=6000, sleep_fn=lambda _: None),
    )
    blk = BlockRecord(
        doc="MS_ALTO_RISCO_2022",
        block_id="fig_retry",
        page=10,
        type="figure",
        image_path="retry_flow.png",
    )

    out = processor.process_figure_block(blk, images_root)
    assert out is not None
    assert caller.flow_attempts == 2
    expected_mermaid = 'flowchart TD\n    A["Hb < 8 g/dL (grave)"] -->|"Sim"| B["Encaminhar"]'
    assert out.flow_mermaid == expected_mermaid

    cached_payloads = [json.loads(p.read_text(encoding="utf-8")) for p in cache_dir.glob("*.json")]
    flowchart_cached = [p for p in cached_payloads if "flow_mermaid" in p]
    assert len(flowchart_cached) == 1
    assert flowchart_cached[0]["flow_mermaid"] == expected_mermaid


def test_flowchart_prompt_contains_mermaid_guardrails():
    prompt_path = Path(__file__).resolve().parents[2] / "prompts" / "vlm_flowchart_v1.md"
    content = prompt_path.read_text(encoding="utf-8")
    assert 'ID["texto"]' in content
    assert 'ID{"texto"}' in content
    assert '-->|"condição"|' in content
    assert "<br/>" in content
    assert "flowchart TD" in content
