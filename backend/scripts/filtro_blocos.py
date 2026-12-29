#!/usr/bin/env python3
"""
Filtro de blocos antes da indexação RAG (Guardiã AI).

Entrada : blocks.jsonl  (um bloco por linha)
          campos: doc, page, type, text, level (opcional, nível do título)
          type: "text" | "title" | "table" | "figure" | "caption" |
                "page_header" | "page_footer" | "list_item"
Saída   : blocks_kept.jsonl      blocos que seguem para o índice
          blocks_dropped.jsonl   blocos descartados, com o motivo (auditoria)

Uso:
  python filtro_blocos.py blocks.jsonl --out filtrado
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuração (ajuste aos títulos reais dos seus PDFs)
# ---------------------------------------------------------------------------
DROP_SECTION_TITLES = {          # descarta a seção até o próximo título do mesmo nível ou superior
    "referencias", "referencias bibliograficas", "bibliografia",
    "bibliografia consultada", "agradecimentos", "anexos", "apendice",
}
FRONT_MATTER_KEYWORDS = (        # só valem nas primeiras páginas
    "ficha catalografica", "isbn", "expediente", "tiragem",
    "impresso no brasil", "distribuicao e informacoes", "elaboracao, distribuicao",
)
FRONT_MATTER_MAX_PAGE = 12
KEEP_TYPES = {"table", "figure", "caption"}   # nunca cortados por tamanho
FURNITURE_TYPES = {"page_header", "page_footer"}

REPEATED_FRACTION = 0.30         # texto em >30% das páginas = moldura
MIN_CHARS = 40
MIN_ALPHA_RATIO = 0.50
TOC_LINE = re.compile(r"(\.{3,}|\s\.\s\.\s\.)\s*\d+\s*$|\s{2,}\d+\s*$")
TOC_FRACTION = 0.40
CITATION_HINTS = re.compile(
    r"(et al\.?|doi:|https?://|\b(19|20)\d{2}\)|\bv\.\s?\d+|\bp\.\s?\d+-\d+)",
    re.IGNORECASE,
)
CITATION_DENSITY = 0.5           # fração de linhas com cara de referência


# ---------------------------------------------------------------------------
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def norm_title(s: str) -> str:
    s = norm(s)
    s = re.sub(r"^\d+(\s\d+)*\s+", "", s)     # remove numeração "7 2 "
    return re.sub(r"\s+", " ", s)


def alpha_ratio(s: str) -> float:
    s = s.replace(" ", "")
    return sum(c.isalpha() for c in s) / len(s) if s else 0.0


def toc_ratio(text: str) -> float:
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 3:
        return 0.0
    return sum(bool(TOC_LINE.search(l)) for l in lines) / len(lines)


def citation_ratio(text: str) -> float:
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 3:
        return 0.0
    return sum(bool(CITATION_HINTS.search(l)) for l in lines) / len(lines)


# ---------------------------------------------------------------------------
def find_repeated_furniture(blocks):
    """Textos curtos que se repetem em muitas páginas (cabeçalho/rodapé)."""
    pages_by_doc = defaultdict(set)
    seen = defaultdict(lambda: defaultdict(set))   # doc -> texto -> páginas
    for b in blocks:
        pages_by_doc[b["doc"]].add(b["page"])
        if b["type"] in KEEP_TYPES or len(b["text"]) > 120:
            continue
        key = re.sub(r"\d+", "#", norm(b["text"]))  # ignora o nº da página
        if key:
            seen[b["doc"]][key].add(b["page"])
    repeated = defaultdict(set)
    for doc, keys in seen.items():
        total = max(len(pages_by_doc[doc]), 1)
        for key, pages in keys.items():
            if len(pages) / total > REPEATED_FRACTION and len(pages) >= 5:
                repeated[doc].add(key)
    return repeated


def page_is_title_only(page_blocks):
    body = [b for b in page_blocks
            if b["type"] not in FURNITURE_TYPES | {"title"}]
    chars = sum(len(b["text"]) for b in body)
    has_special = any(b["type"] in KEEP_TYPES for b in body)
    return chars < 120 and not has_special and any(b["type"] == "title" for b in page_blocks)


def filter_blocks(blocks):
    repeated = find_repeated_furniture(blocks)
    by_page = defaultdict(list)
    for b in blocks:
        by_page[(b["doc"], b["page"])].append(b)
    title_only_pages = {k for k, v in by_page.items() if page_is_title_only(v)}

    kept, dropped = [], []
    skip_level = {}      # doc -> nível do título que iniciou a seção descartada
    seen_hashes = set()

    def drop(b, reason):
        dropped.append({**b, "drop_reason": reason})

    for b in blocks:
        doc, page, typ, text = b["doc"], b["page"], b["type"], b["text"].strip()

        # 1. moldura
        if typ in FURNITURE_TYPES:
            drop(b, "moldura_rotulada"); continue
        if typ not in KEEP_TYPES and re.sub(r"\d+", "#", norm(text)) in repeated[doc]:
            drop(b, "moldura_repetida"); continue

        # 3. seções descartáveis (processadas em ordem de leitura)
        if typ == "title":
            level = b.get("level", 1)
            if doc in skip_level and level <= skip_level[doc]:
                del skip_level[doc]           # a seção descartável terminou
            if norm_title(text) in DROP_SECTION_TITLES:
                skip_level[doc] = level
                drop(b, "titulo_de_secao_descartavel"); continue
        if doc in skip_level and typ not in KEEP_TYPES:
            drop(b, "dentro_de_secao_descartavel"); continue

        # 2. páginas inteiras
        if (doc, page) in title_only_pages and typ in {"title", "text"}:
            drop(b, "pagina_so_titulo"); continue
        if page <= FRONT_MATTER_MAX_PAGE and any(k in norm(text) for k in FRONT_MATTER_KEYWORDS):
            drop(b, "pagina_inicial_expediente"); continue
        if typ not in KEEP_TYPES and toc_ratio(text) >= TOC_FRACTION:
            drop(b, "sumario"); continue

        # 4. blocos individuais
        if typ not in KEEP_TYPES:
            if len(text) < MIN_CHARS and typ != "title":
                drop(b, "muito_curto"); continue
            if alpha_ratio(text) < MIN_ALPHA_RATIO:
                drop(b, "pouca_letra"); continue
            if citation_ratio(text) >= CITATION_DENSITY:
                drop(b, "parece_bibliografia"); continue
            h = hash(norm(text))
            if h in seen_hashes:
                drop(b, "duplicado"); continue
            seen_hashes.add(h)

        kept.append(b)
    return kept, dropped


# ---------------------------------------------------------------------------
def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("blocks", type=Path)
    ap.add_argument("--out", type=Path, default=Path("filtrado"))
    args = ap.parse_args()

    blocks = read_jsonl(args.blocks)
    kept, dropped = filter_blocks(blocks)
    args.out.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.out / "blocks_kept.jsonl", kept)
    write_jsonl(args.out / "blocks_dropped.jsonl", dropped)

    print(f"Blocos: {len(blocks)} | mantidos: {len(kept)} | descartados: {len(dropped)}")
    for reason, n in Counter(d["drop_reason"] for d in dropped).most_common():
        print(f"  {reason}: {n}")
    print(f"Revise {args.out / 'blocks_dropped.jsonl'} antes de indexar.")


if __name__ == "__main__":
    main()
