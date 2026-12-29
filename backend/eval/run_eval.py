import argparse
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from services.rag_service import Hit, RagService, get_rag_service


def is_hit_relevant(hit: Hit, question: dict[str, Any]) -> bool:
    """Verifica relevância de um hit contra gabarito por chunk_id, doc+página ou palavras-chave."""
    expected_ids = set(question.get("expected_chunk_ids") or [])
    if expected_ids and hit.chunk_id in expected_ids:
        return True

    expected_doc = question.get("expected_doc")
    if expected_doc and hit.doc != expected_doc:
        return False

    expected_pages = {str(p) for p in (question.get("expected_pages") or [])}
    if expected_pages:
        hit_pages = set(hit.page_labels) | {str(p) for p in range(hit.page_start, hit.page_end + 1)}
        if not (expected_pages & hit_pages):
            return False

    expected_keywords = [kw.lower() for kw in (question.get("expected_keywords") or [])]
    if expected_keywords:
        haystack = hit.content.lower()
        return any(kw in haystack for kw in expected_keywords)

    return bool(expected_doc)


def recall_at_k(hits: list[Hit], question: dict[str, Any], k: int) -> float:
    """Retorna 1.0 se ao menos um trecho relevante aparece no top-k; caso contrário 0.0."""
    top = hits[:k]
    return 1.0 if any(is_hit_relevant(h, question) for h in top) else 0.0


def evaluate_mode(
    service: RagService,
    questions: list[dict[str, Any]],
    mode: str,
) -> dict[str, Any]:
    """Executa avaliação completa para um modo (`vector_only`, `bm25_only`, `hybrid_rrf`)."""
    answerable = [q for q in questions if q.get("expect_found", True)]
    unanswerable = [q for q in questions if not q.get("expect_found", True)]

    recalls: dict[int, list[float]] = {1: [], 3: [], 5: []}
    by_category: dict[str, list[float]] = defaultdict(list)
    latencies_ms: list[float] = []

    for q in answerable:
        t0 = time.perf_counter()
        result = service.retrieve(query=q["query"], k=5, mode=mode, min_score=0.0)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        for k_val in (1, 3, 5):
            r = recall_at_k(result.hits, q, k_val)
            recalls[k_val].append(r)
        by_category[q["category"]].append(recall_at_k(result.hits, q, 5))

    rejected_correctly = 0
    for q in unanswerable:
        t0 = time.perf_counter()
        result = service.retrieve(query=q["query"], k=5, mode=mode)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        if not result.found:
            rejected_correctly += 1

    def _mean(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    lat_sorted = sorted(latencies_ms)
    p95_idx = min(len(lat_sorted) - 1, int(round(0.95 * len(lat_sorted)))) if lat_sorted else 0

    return {
        "mode": mode,
        "recall@1": _mean(recalls[1]),
        "recall@3": _mean(recalls[3]),
        "recall@5": _mean(recalls[5]),
        "recall@5_by_category": {cat: _mean(vals) for cat, vals in by_category.items()},
        "unanswerable_accuracy": round(rejected_correctly / len(unanswerable), 4)
        if unanswerable
        else 1.0,
        "latency_p50_ms": round(statistics.median(lat_sorted), 2) if lat_sorted else 0.0,
        "latency_p95_ms": round(lat_sorted[p95_idx], 2) if lat_sorted else 0.0,
    }


def render_markdown_report(results: list[dict[str, Any]]) -> str:
    """Gera relatório comparativo em Markdown."""
    lines = [
        "# Relatório de Avaliação do RAG — Guardiã AI (Fase F8)\n",
        "| Modo | Recall@1 | Recall@3 | Recall@5 | Sem Resposta | Latência p50 (ms) | Latência p95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| `{r['mode']}` | {r['recall@1']:.2f} | {r['recall@3']:.2f} | "
            f"{r['recall@5']:.2f} | {r['unanswerable_accuracy']:.2f} | "
            f"{r['latency_p50_ms']:.1f} | {r['latency_p95_ms']:.1f} |"
        )
    lines.append("\n## Recall@5 por Categoria\n")
    for r in results:
        lines.append(f"### `{r['mode']}`")
        for cat, val in r["recall@5_by_category"].items():
            lines.append(f"- `{cat}`: {val:.2f}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Executa avaliação Recall@k comparativa do RAG.")
    parser.add_argument(
        "--questions",
        type=Path,
        default=Path(__file__).resolve().parent / "questions.yaml",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "docs" / "eval_rag.md",
    )
    args = parser.parse_args()

    payload = yaml.safe_load(args.questions.read_text(encoding="utf-8"))
    questions = payload.get("questions", [])
    service = get_rag_service()

    results = [
        evaluate_mode(service, questions, mode)
        for mode in ("vector_only", "bm25_only", "hybrid_rrf")
    ]
    report = render_markdown_report(results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
