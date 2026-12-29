#!/usr/bin/env python3
"""
Diagnóstico prévio de PDFs para ingestão RAG (Guardiã AI).

Para cada página, reporta:
  - rotação declarada (/Rotate) e orientação real do texto nativo
  - quantidade de texto nativo
  - tabelas detectadas por linhas (find_tables)
  - imagens embutidas: posição, tamanho, cobertura da página, texto sobreposto
  - quantidade de desenhos vetoriais (pista de diagramas vetoriais)
  - sinalizações (flags) que dizem o que fazer com a página

Saídas (em --out):
  page_report.csv     uma linha por página
  image_report.csv    uma linha por imagem embutida
  report.json         tudo em formato estruturado
  tabelas_multipagina.json   tabelas que começam numa página e terminam em outra
  images/             (--extract-images) bitmaps candidatos a fluxograma/tabela
  previews/           (--previews) páginas sinalizadas renderizadas
  <nome>_normalizado.pdf   (--normalize) cópia com páginas giradas para leitura

Uso:
  pip install pymupdf
  python diagnostico_pdf.py doc1.pdf doc2.pdf --out diagnostico \
         --extract-images --previews --normalize

Nenhuma etapa usa rede, LLM ou GPU.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

try:
    import pymupdf  # PyMuPDF >= 1.24
except ImportError:  # pragma: no cover
    try:
        import fitz as pymupdf  # versões antigas
    except ImportError:
        sys.exit("Instale o PyMuPDF: pip install pymupdf")

# ----------------------------------------------------------------------------
# Limiares (ajuste se necessário)
# ----------------------------------------------------------------------------
MIN_NATIVE_CHARS = 30          # abaixo disso a página é "sem texto nativo"
DECORATIVE_AREA_FRAC = 0.01    # imagem < 1% da página
DECORATIVE_MIN_PX = 80         # imagem com lado < 80 px
SCAN_COVERAGE = 0.80           # imagem cobrindo >= 80% da página
FIGURE_MIN_AREA_FRAC = 0.02    # imagem >= 2% é candidata a figura/tabela-imagem
TEXT_OVER_IMAGE_MAX = 25       # poucos caracteres sobre a imagem => imagem "pura"
MIXED_ORIENTATION_SHARE = 0.15 # segunda orientação com >15% dos caracteres
SKEW_TOLERANCE_DEG = 15        # desvio aceito em relação a múltiplos de 90
MANY_DRAWINGS = 200            # muitos traços vetoriais


# ----------------------------------------------------------------------------
# Utilidades geométricas
# ----------------------------------------------------------------------------
def unrotated_rect(page) -> "pymupdf.Rect":
    """Retângulo da página no espaço sem rotação (o mesmo do texto/imagens)."""
    return page.rect * page.derotation_matrix


def rect_area(r) -> float:
    return max(0.0, r.width) * max(0.0, r.height)


def clipped_area(r, page_rect) -> float:
    inter = pymupdf.Rect(r) & page_rect
    return 0.0 if inter.is_empty else rect_area(inter)


# ----------------------------------------------------------------------------
# Orientação do texto
# ----------------------------------------------------------------------------
def analyze_text(page):
    """
    Retorna (total_chars, orientacoes, linhas)
    orientacoes: Counter {0|90|180|270: n_chars} em ângulo anti-horário
                 do texto no espaço sem rotação.
    linhas: lista de (bbox, n_chars) para checar texto sobre imagens.
    """
    d = page.get_text("dict")
    buckets = Counter()
    lines = []
    total = 0
    skewed = 0
    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            n = sum(len(s.get("text", "").strip()) for s in ln.get("spans", []))
            if n == 0:
                continue
            dx, dy = ln.get("dir", (1.0, 0.0))
            # y cresce para baixo: ângulo anti-horário = atan2(-dy, dx)
            ang = math.degrees(math.atan2(-dy, dx)) % 360
            nearest = int(round(ang / 90.0)) % 4 * 90
            dev = min(abs(ang - nearest), 360 - abs(ang - nearest))
            if dev > SKEW_TOLERANCE_DEG:
                skewed += n
            buckets[nearest] += n
            total += n
            lines.append((pymupdf.Rect(ln["bbox"]), n))
    return total, buckets, lines, skewed


def text_inside(rect, lines) -> int:
    """Caracteres cujas linhas têm o centro dentro do retângulo."""
    count = 0
    for lr, n in lines:
        cx, cy = (lr.x0 + lr.x1) / 2, (lr.y0 + lr.y1) / 2
        if rect.x0 <= cx <= rect.x1 and rect.y0 <= cy <= rect.y1:
            count += n
    return count


# ----------------------------------------------------------------------------
# Imagens e tabelas
# ----------------------------------------------------------------------------
def analyze_images(page, page_rect, lines):
    out = []
    try:
        infos = page.get_image_info(xrefs=True)
    except Exception:
        infos = []
    page_area = rect_area(page_rect) or 1.0
    for info in infos:
        bbox = pymupdf.Rect(info["bbox"])
        area_frac = clipped_area(bbox, page_rect) / page_area
        w, h = info.get("width", 0), info.get("height", 0)
        chars_over = text_inside(bbox, lines)
        decorative = (
            area_frac < DECORATIVE_AREA_FRAC
            or min(w, h) < DECORATIVE_MIN_PX
        )
        if decorative:
            kind = "decorativa_provavel"
        elif area_frac >= SCAN_COVERAGE and chars_over < MIN_NATIVE_CHARS:
            kind = "pagina_escaneada_provavel"
        elif area_frac >= SCAN_COVERAGE:
            # imagem do tamanho da pagina COM texto selecionavel por cima:
            # tipico de PDF escaneado com OCR embutido
            kind = "pagina_escaneada_com_ocr"
        elif area_frac >= FIGURE_MIN_AREA_FRAC and chars_over <= TEXT_OVER_IMAGE_MAX:
            kind = "figura_candidata"  # fluxograma ou tabela-imagem: VLM decide
        else:
            kind = "imagem_com_texto_sobreposto"
        out.append(
            {
                "xref": info.get("xref", 0),
                "bbox": [round(v, 1) for v in bbox],
                "px": [w, h],
                "area_frac": round(area_frac, 3),
                "chars_over": chars_over,
                "kind": kind,
            }
        )
    return out


def _collect_tables(page, strategy, **kw):
    found = page.find_tables(strategy=strategy, **kw)
    out = []
    for t in found.tables:
        try:
            cells = t.extract()
        except Exception:
            cells = []
        n_cells = sum(len(r) for r in cells) or 1
        filled = sum(1 for r in cells for c in r if c and str(c).strip())
        out.append(
            {
                "bbox": [round(v, 1) for v in t.bbox],
                "rows": t.row_count,
                "cols": t.col_count,
                "filled_ratio": round(filled / n_cells, 2),
                "strategy": strategy,
                "preview": [[(c or "").strip()[:25] for c in r] for r in cells[:2]],
            }
        )
    return out


def _norm_header(preview) -> str:
    if not preview:
        return ""
    cells = [" ".join(str(c).lower().split()) for c in preview[0]]
    return "|".join(cells)


def annotate_continuation_markers(page, tables):
    """Marca, em cada tabela, se ha a palavra 'continua' logo abaixo ou
    'continuacao' logo acima (convencao comum em manuais)."""
    try:
        words = page.get_text("words")
    except Exception:
        words = []
    for t in tables:
        x0, y0, x1, y1 = t["bbox"]
        below = above = False
        for w in words:
            wx0, wy0, wx1, wy1, txt = w[:5]
            token = txt.lower().strip(".:;()- ")
            token = token.replace("ç", "c").replace("ã", "a")
            if token == "continua" and 0 <= wy0 - y1 < 50 and wx1 > x0 and wx0 < x1:
                below = True
            if token == "continuacao" and 0 <= y0 - wy1 < 50 and wx1 > x0 and wx0 < x1:
                above = True
        t["marker_below"] = below
        t["marker_above"] = above
        t["header"] = _norm_header(t.get("preview"))
    return tables


def analyze_tables(page, mode="auto"):
    """
    mode: "lines" | "text" | "auto" (lines e, se nada, text como fallback).
    Tabelas achadas por "text" sao apenas PROVAVEIS (podem ser texto em colunas).
    """
    err = ""
    tables = []
    try:
        if mode in ("lines", "auto"):
            tables = _collect_tables(page, "lines")
        if not tables and mode in ("text", "auto"):
            cand = _collect_tables(page, "text")
            tables = [
                t for t in cand
                if t["rows"] >= 3 and t["cols"] >= 2 and t["filled_ratio"] >= 0.5
            ]
    except Exception as exc:
        err = f"find_tables falhou: {exc}"
    tables.sort(key=lambda t: t["bbox"][1])          # ordem de leitura (topo -> base)
    annotate_continuation_markers(page, tables)
    return tables, err


def count_drawings(page) -> int:
    try:
        return len(page.get_drawings())
    except Exception:
        return -1


# ----------------------------------------------------------------------------
# Análise de uma página
# ----------------------------------------------------------------------------
def analyze_page(doc_name, page, skip_drawings=False, table_mode="auto"):
    page_rect = unrotated_rect(page)
    total_chars, buckets, lines, skewed_chars = analyze_text(page)
    images = analyze_images(page, page_rect, lines)
    tables, table_err = analyze_tables(page, table_mode)
    drawings = -1 if skip_drawings else count_drawings(page)

    declared = page.rotation  # 0, 90, 180, 270 (horário)
    dominant_text = buckets.most_common(1)[0][0] if buckets else None
    mixed = False
    if len(buckets) > 1 and total_chars:
        second = buckets.most_common(2)[1][1]
        mixed = second / total_chars > MIXED_ORIENTATION_SHARE

    # Orientação aparente (como o leitor exibe): texto - rotação da página
    apparent = None
    needs_rotation_to = None
    if dominant_text is not None:
        apparent = (dominant_text - declared) % 360
        # Rotação que deixa o texto na horizontal ao exibir
        needs_rotation_to = dominant_text % 360

    flags = []
    if total_chars < MIN_NATIVE_CHARS:
        flags.append("SEM_TEXTO_NATIVO")
    if declared != 0:
        flags.append(f"ROTATE_DECLARADO_{declared}")
    if apparent not in (None, 0):
        flags.append(f"TEXTO_DEITADO_{apparent}")  # corrigir na normalização
    if mixed:
        flags.append("ORIENTACAO_MISTA")
    if total_chars and skewed_chars / total_chars > 0.10:
        flags.append("TEXTO_INCLINADO")
    kinds = [i["kind"] for i in images]
    if "pagina_escaneada_provavel" in kinds:
        flags.append("PAGINA_ESCANEADA")
    n_fig = kinds.count("figura_candidata")
    if n_fig:
        flags.append(f"FIGURAS_CANDIDATAS_{n_fig}")
    n_lines = sum(1 for t in tables if t["strategy"] == "lines")
    n_text = len(tables) - n_lines
    if n_lines:
        flags.append(f"TABELAS_NATIVAS_{n_lines}")
    if n_text:
        flags.append(f"TABELAS_PROVAVEIS_TEXTO_{n_text}")
    if "pagina_escaneada_com_ocr" in kinds:
        flags.append("PAGINA_ESCANEADA_COM_OCR")
    if n_fig and tables:
        flags.append("PAGINA_MISTA_TABELA_E_FIGURA")
    if drawings > MANY_DRAWINGS and not tables:
        flags.append("MUITO_VETOR_SEM_TABELA")  # possível diagrama vetorial
    if table_err:
        flags.append("ERRO_FIND_TABLES")

    needs_review = any(
        f.startswith(("TEXTO_DEITADO", "ORIENTACAO_MISTA", "PAGINA_ESCANEADA",
                      "TABELAS_PROVAVEIS",
                      "TEXTO_INCLINADO", "FIGURAS_CANDIDATAS",
                      "PAGINA_MISTA", "SEM_TEXTO", "MUITO_VETOR", "ERRO"))
        for f in flags
    )

    return {
        "doc": doc_name,
        "page": page.number + 1,
        "rotate_declared": declared,
        "text_orientation_ccw": dominant_text,
        "apparent_orientation": apparent,
        "set_rotation_to_fix": needs_rotation_to if apparent not in (None, 0) else None,
        "native_chars": total_chars,
        "tables_native": len(tables),
        "images_total": len(images),
        "images_figure_candidates": n_fig,
        "images_decorative": kinds.count("decorativa_provavel"),
        "vector_drawings": drawings,
        "flags": flags,
        "page_height": round(page_rect.height, 1),
        "continues_next": False,
        "continuation_of_prev": False,
        "needs_review": needs_review,
        "tables": tables,
        "images": images,
    }


# ----------------------------------------------------------------------------
# Saídas auxiliares
# ----------------------------------------------------------------------------
def link_continued_tables(reports):
    """Liga a ultima tabela de uma pagina a primeira da seguinte quando o
    cabecalho se repete (e/ou ha marcadores 'continua'/'continuacao')."""
    links = []
    for a, b in zip(reports, reports[1:]):
        if not a["tables"] or not b["tables"] or a["doc"] != b["doc"]:
            continue
        ta, tb = a["tables"][-1], b["tables"][0]
        if not ta["header"] or ta["header"] != tb["header"]:
            continue
        has_marker = ta["marker_below"] or tb["marker_above"]
        if not has_marker:
            # sem marcadores: exige posicao compativel (termina na parte de baixo
            # da pagina e a seguinte comeca na parte de cima)
            ends_low = ta["bbox"][3] > 0.55 * a["page_height"]
            starts_high = tb["bbox"][1] < 0.45 * b["page_height"]
            if not (ends_low and starts_high):
                continue
        a["continues_next"] = True
        b["continuation_of_prev"] = True
        a["flags"].append("TABELA_CONTINUA_NA_PROXIMA")
        b["flags"].append("TABELA_CONTINUACAO_DA_ANTERIOR")
        a["needs_review"] = b["needs_review"] = True
        links.append(
            {
                "doc": a["doc"],
                "pages": [a["page"], b["page"]],
                "confidence": "cabecalho+marcador" if has_marker else "so_cabecalho",
            }
        )
    return links


def extract_image(doc, xref, dest: Path) -> bool:
    try:
        pix = pymupdf.Pixmap(doc, xref)
        if pix.colorspace and pix.colorspace.n > 3:  # CMYK -> RGB
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        pix.save(str(dest))
        return True
    except Exception:
        return False


def render_preview(page, dest: Path, dpi=80):
    page.get_pixmap(dpi=dpi).save(str(dest))


def write_normalized(doc, reports, dest: Path):
    """Cópia do PDF com cada página girada para o texto ficar na horizontal."""
    changed = 0
    for rep in reports:
        fix = rep["set_rotation_to_fix"]
        if fix is not None and not rep["flags"].count("ORIENTACAO_MISTA"):
            doc[rep["page"] - 1].set_rotation(fix)
            changed += 1
    doc.save(str(dest))
    return changed


# ----------------------------------------------------------------------------
# Principal
# ----------------------------------------------------------------------------
def process_pdf(path: Path, out: Path, args):
    doc = pymupdf.open(path)
    name = path.stem
    reports = []
    for page in doc:
        reports.append(analyze_page(name, page, args.skip_drawings, args.table_mode))

    if args.extract_images:
        img_dir = out / "images"
        img_dir.mkdir(parents=True, exist_ok=True)
        for rep in reports:
            for img in rep["images"]:
                if img["kind"] in ("figura_candidata", "pagina_escaneada_provavel",
                                   "pagina_escaneada_com_ocr",
                                   "imagem_com_texto_sobreposto"):
                    dest = img_dir / f"{name}_p{rep['page']:04d}_x{img['xref']}.png"
                    ok = extract_image(doc, img["xref"], dest)
                    img["file"] = str(dest) if ok else None

    if args.previews:
        prev_dir = out / "previews"
        prev_dir.mkdir(parents=True, exist_ok=True)
        for rep in reports:
            if rep["needs_review"]:
                render_preview(doc[rep["page"] - 1],
                               prev_dir / f"{name}_p{rep['page']:04d}.png")

    normalized = None
    if args.normalize:
        dest = out / f"{name}_normalizado.pdf"
        normalized = (str(dest), write_normalized(doc, reports, dest))

    doc.close()
    links = link_continued_tables(reports)
    return reports, normalized, links


def write_reports(all_reports, out: Path):
    cols = ["doc", "page", "rotate_declared", "text_orientation_ccw",
            "apparent_orientation", "set_rotation_to_fix", "native_chars",
            "tables_native", "images_total", "images_figure_candidates",
            "images_decorative", "vector_drawings", "continues_next",
            "continuation_of_prev", "needs_review", "flags"]
    with open(out / "page_report.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in all_reports:
            row = dict(r)
            row["flags"] = ";".join(r["flags"])
            w.writerow(row)

    with open(out / "image_report.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["doc", "page", "xref", "kind", "area_frac", "px_w", "px_h",
                    "chars_over", "bbox", "file"])
        for r in all_reports:
            for i in r["images"]:
                w.writerow([r["doc"], r["page"], i["xref"], i["kind"],
                            i["area_frac"], i["px"][0], i["px"][1],
                            i["chars_over"], i["bbox"], i.get("file", "")])

    with open(out / "report.json", "w", encoding="utf-8") as f:
        json.dump(all_reports, f, ensure_ascii=False, indent=2)


def print_summary(doc_name, reports, normalized, links=()):
    n = len(reports)
    flag_count = Counter()
    for r in reports:
        for fl in r["flags"]:
            flag_count[fl.rsplit("_", 1)[0] if fl[-1].isdigit() else fl] += 1
    review = [r["page"] for r in reports if r["needs_review"]]
    with_tables = [r["page"] for r in reports
                   if any(t["strategy"] == "lines" for t in r["tables"])]
    with_text_tables = [r["page"] for r in reports
                        if any(t["strategy"] == "text" for t in r["tables"])]
    ocr_pages = [r["page"] for r in reports if "PAGINA_ESCANEADA_COM_OCR" in r["flags"]]
    with_figs = [r["page"] for r in reports if r["images_figure_candidates"]]
    rotated = [r["page"] for r in reports
               if r["apparent_orientation"] not in (None, 0)]
    no_text = [r["page"] for r in reports if "SEM_TEXTO_NATIVO" in r["flags"]]

    def fmt(pages, limit=25):
        if not pages:
            return "nenhuma"
        s = ", ".join(map(str, pages[:limit]))
        return s + (f" ... (+{len(pages) - limit})" if len(pages) > limit else "")

    print(f"\n=== {doc_name}: {n} páginas ===")
    print(f"  Páginas com tabela nativa detectada : {len(with_tables)}  -> {fmt(with_tables)}")
    print(f"  Páginas com tabela PROVÁVEL (texto)  : {len(with_text_tables)}  -> {fmt(with_text_tables)}")
    print(f"  Páginas escaneadas com OCR embutido  : {len(ocr_pages)}  -> {fmt(ocr_pages)}")
    print(f"  Páginas com figura candidata        : {len(with_figs)}  -> {fmt(with_figs)}")
    print(f"  Páginas com texto deitado/rotacionado: {len(rotated)}  -> {fmt(rotated)}")
    print(f"  Páginas sem texto nativo            : {len(no_text)}  -> {fmt(no_text)}")
    print(f"  Páginas para revisão manual         : {len(review)}  ({100 * len(review) / max(n, 1):.0f}%)")
    print("  Flags (páginas por tipo):")
    for k, v in flag_count.most_common():
        print(f"    {k}: {v}")
    print(f"  Tabelas que atravessam páginas       : {len(links)}")
    for lk in links:
        print(f"    páginas {lk['pages'][0]} -> {lk['pages'][1]} ({lk['confidence']})")
    if normalized:
        print(f"  PDF normalizado: {normalized[0]} ({normalized[1]} páginas giradas)")


def probe_pages(pdf: Path, pages, out: Path):
    """Depuracao: por que uma pagina com tabela conhecida nao foi detectada?"""
    out.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf)
    for pno in pages:
        if not 1 <= pno <= len(doc):
            print(f"[aviso] pagina {pno} fora do intervalo (1-{len(doc)})")
            continue
        page = doc[pno - 1]
        prect = unrotated_rect(page)
        chars, buckets, lines, _ = analyze_text(page)
        imgs = analyze_images(page, prect, lines)
        print(f"\n=== {pdf.name} - pagina {pno} ===")
        print(f"  rotacao declarada: {page.rotation} | orientacao do texto (ccw): {dict(buckets)}")
        print(f"  caracteres nativos: {chars}")
        print(f"  imagens (tipo, cobertura, chars sobre a imagem): "
              f"{[(i['kind'], i['area_frac'], i['chars_over']) for i in imgs]}")
        try:
            dr = page.get_drawings()
            kinds = Counter(item[0] for d in dr for item in d["items"])  # l=linha re=retangulo c=curva qu=quad
            fills = sum(1 for d in dr if d.get("fill") is not None)
            print(f"  desenhos vetoriais: {len(dr)} | itens: {dict(kinds)} | com preenchimento: {fills}")
        except Exception as exc:
            print(f"  desenhos: erro {exc}")
        marks = []
        for strat in ("lines", "lines_strict", "text"):
            try:
                found = _collect_tables(page, strat)
            except Exception as exc:
                print(f"  find_tables[{strat}]: erro {exc}")
                continue
            print(f"  find_tables[{strat}]: {len(found)} tabela(s)")
            for t in found:
                print(f"     {t['rows']}x{t['cols']} bbox={t['bbox']} preenchimento={t['filled_ratio']}")
                for row in t["preview"]:
                    print(f"        {row}")
                marks.append((strat, t["bbox"]))
        shape = page.new_shape()
        colors = {"lines": (0, 0.6, 0), "lines_strict": (0, 0, 0.9), "text": (0.9, 0.4, 0)}
        for strat, bb in marks:
            shape.draw_rect(pymupdf.Rect(bb))
            shape.finish(color=colors[strat], width=1.5)
        shape.commit()
        dest = out / f"probe_{pdf.stem}_p{pno:04d}.png"
        page.get_pixmap(dpi=90).save(str(dest))
        print(f"  imagem com as caixas (verde=lines, azul=strict, laranja=text): {dest}")
    doc.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdfs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=Path("diagnostico"))
    ap.add_argument("--extract-images", action="store_true",
                    help="salva os bitmaps embutidos relevantes em PNG")
    ap.add_argument("--previews", action="store_true",
                    help="renderiza as páginas sinalizadas para revisão visual")
    ap.add_argument("--normalize", action="store_true",
                    help="gera cópia do PDF com páginas giradas para leitura")
    ap.add_argument("--skip-drawings", action="store_true",
                    help="não conta desenhos vetoriais (mais rápido em PDFs enormes)")
    ap.add_argument("--table-strategy", dest="table_mode", default="auto",
                    choices=["auto", "lines", "text"],
                    help="auto = linhas e, sem resultado, texto alinhado (padrao)")
    ap.add_argument("--probe", type=int, nargs="+", metavar="PAGINA",
                    help="modo depuracao: detalha as paginas indicadas (comecam em 1) e sai")
    args = ap.parse_args()

    if args.probe:
        for pdf in args.pdfs:
            probe_pages(pdf, args.probe, args.out)
        return

    args.out.mkdir(parents=True, exist_ok=True)
    all_reports = []
    all_links = []
    for pdf in args.pdfs:
        if not pdf.exists():
            print(f"[aviso] não encontrado: {pdf}", file=sys.stderr)
            continue
        print(f"Analisando {pdf} ...", flush=True)
        reports, normalized, links = process_pdf(pdf, args.out, args)
        all_reports.extend(reports)
        all_links.extend(links)
        print_summary(pdf.stem, reports, normalized, links)

    if all_reports:
        write_reports(all_reports, args.out)
        with open(args.out / "tabelas_multipagina.json", "w", encoding="utf-8") as f:
            json.dump(all_links, f, ensure_ascii=False, indent=2)
        print(f"\nRelatórios em: {args.out.resolve()}")
        print("Abra page_report.csv e filtre needs_review = True para ver as páginas críticas.")


if __name__ == "__main__":
    main()
