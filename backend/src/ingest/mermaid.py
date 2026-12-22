import re

MERMAID_HEADER_RE = re.compile(
    r"^\s*(?:flowchart|graph)\s+(?:TD|TB|BT|RL|LR)\b",
    re.IGNORECASE,
)
MERMAID_DIRECTIVE_RE = re.compile(
    r"^\s*(?:subgraph|end|classDef|class|style|linkStyle|click)\b",
    re.IGNORECASE,
)
NODE_DELIMITERS: tuple[tuple[str, str], ...] = (
    ("[[", "]]"),
    ("{{", "}}"),
    ("([", "])"),
    ("((", "))"),
    ("[", "]"),
    ("{", "}"),
    ("(", ")"),
)


def _strip_markdown_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _unwrap_outer_quotes(text: str) -> str:
    stripped = text.strip()
    if len(stripped) >= 2 and stripped.startswith('"') and stripped.endswith('"'):
        return stripped[1:-1]
    return stripped


def _normalize_node_label(raw_label: str) -> str:
    unwrapped = _unwrap_outer_quotes(raw_label)
    parts = re.split(r"\\n|\n", unwrapped)
    cleaned_parts = [part.strip() for part in parts if part.strip()]
    joined = "<br/>".join(cleaned_parts)
    joined = joined.replace('\\"', "'").replace('"', "'")
    return joined


def _normalize_edge_label(raw_label: str) -> str:
    unwrapped = _unwrap_outer_quotes(raw_label)
    normalized = unwrapped.replace("\\n", " ").replace("\n", " ")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = normalized.replace('\\"', "'").replace('"', "'")
    return normalized


def _is_id_char(ch: str) -> bool:
    return ch.isalnum() or ch in ("_", "-")


def _consume_quoted_content(
    body: str,
    start: int,
    close_delim: str,
) -> tuple[str, int]:
    """Lê conteúdo que começa com aspas duplas até `\"<close_delim>`."""
    length = len(body)
    j = start + 1
    close_len = len(close_delim)
    while j < length:
        if body[j] == "\\" and j + 1 < length and body[j + 1] == '"':
            j += 2
            continue
        if body[j] == '"' and body[j + 1 : j + 1 + close_len] == close_delim:
            return body[start : j + 1], j + 1 + close_len
        j += 1
    raise ValueError(f"Rótulo Mermaid com aspas ou delimitador '{close_delim}' não fechado.")


def _consume_node_label(
    body: str,
    start: int,
    open_delim: str,
    close_delim: str,
) -> tuple[str, int]:
    """Lê conteúdo de nó começando imediatamente após `open_delim`."""
    length = len(body)
    if start < length and body[start] == '"':
        return _consume_quoted_content(body, start, close_delim)

    open_len = len(open_delim)
    close_len = len(close_delim)
    depth = 1
    j = start
    while j < length:
        if body[j : j + close_len] == close_delim:
            depth -= 1
            if depth == 0:
                return body[start:j], j + close_len
            j += close_len
            continue
        if body[j : j + open_len] == open_delim:
            depth += 1
            j += open_len
            continue
        j += 1
    raise ValueError(f"Delimitador de nó Mermaid '{open_delim}...{close_delim}' não fechado.")


def _consume_edge_label(body: str, start: int) -> tuple[str, int]:
    """Lê conteúdo de aresta começando imediatamente após `|`."""
    length = len(body)
    if start < length and body[start] == '"':
        return _consume_quoted_content(body, start, "|")

    j = start
    while j < length:
        if body[j] == "|":
            return body[start:j], j + 1
        j += 1
    raise ValueError("Rótulo de aresta Mermaid '|...|' não fechado.")


def _match_node_delimiter(body: str, pos: int) -> tuple[str, str] | None:
    for open_delim, close_delim in NODE_DELIMITERS:
        if body.startswith(open_delim, pos):
            return open_delim, close_delim
    return None


def _is_preserved_line(body: str, pos: int) -> bool:
    line_end = body.find("\n", pos)
    line = body[pos:] if line_end == -1 else body[pos:line_end]
    stripped = line.lstrip()
    if not stripped:
        return True
    if stripped.startswith("%%"):
        return True
    return bool(MERMAID_DIRECTIVE_RE.match(line))


def _sanitize_body(body: str) -> str:
    out: list[str] = []
    i = 0
    length = len(body)
    at_line_start = True

    while i < length:
        if at_line_start and _is_preserved_line(body, i):
            line_end = body.find("\n", i)
            if line_end == -1:
                out.append(body[i:])
                break
            out.append(body[i : line_end + 1])
            i = line_end + 1
            at_line_start = True
            continue

        ch = body[i]

        if ch == "\n":
            out.append(ch)
            i += 1
            at_line_start = True
            continue

        if ch == "|" :
            raw_label, next_i = _consume_edge_label(body, i + 1)
            label = _normalize_edge_label(raw_label)
            out.append(f'|"{label}"|')
            i = next_i
            at_line_start = False
            continue

        if ch.isalnum() or ch == "_":
            j = i
            while j < length and _is_id_char(body[j]):
                # Evita engolir início de seta (`--`, `-.`) como parte do identificador.
                if body[j] == "-" and j + 1 < length and body[j + 1] in ("-", ".", ">"):
                    break
                j += 1
            node_id = body[i:j]
            delim = _match_node_delimiter(body, j)
            if delim is not None:
                open_delim, close_delim = delim
                raw_label, next_i = _consume_node_label(
                    body,
                    j + len(open_delim),
                    open_delim,
                    close_delim,
                )
                label = _normalize_node_label(raw_label)
                out.append(f'{node_id}{open_delim}"{label}"{close_delim}')
                i = next_i
                at_line_start = False
                continue
            out.append(node_id)
            i = j
            at_line_start = False
            continue

        out.append(ch)
        i += 1
        at_line_start = False

    return "".join(out)


def sanitize_flow_mermaid(raw: str) -> str:
    """Valida e sanitiza código Mermaid de fluxograma para sintaxe estrita com aspas duplas."""
    cleaned = _strip_markdown_fences(raw).replace("\r\n", "\n").replace("\r", "\n")
    if not cleaned:
        raise ValueError("flow_mermaid vazio.")

    lines = cleaned.split("\n")
    first_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.strip():
            first_idx = idx
            break
    if first_idx is None:
        raise ValueError("flow_mermaid vazio.")

    header = lines[first_idx].strip()
    if not MERMAID_HEADER_RE.match(header):
        raise ValueError(
            f"flow_mermaid deve iniciar com 'flowchart'/'graph' seguido de direção válida; recebido: {header!r}"
        )

    raw_body = "\n".join(lines[first_idx + 1 :])
    sanitized_body = _sanitize_body(raw_body)
    result = f"{header}\n{sanitized_body}".strip() if sanitized_body.strip() else header

    non_empty_lines = [ln for ln in result.split("\n") if ln.strip()]
    if len(non_empty_lines) < 2:
        raise ValueError("flow_mermaid deve conter o cabeçalho e ao menos uma declaração de nó ou aresta.")

    for ln in non_empty_lines:
        if ln.lstrip().startswith("%%"):
            continue
        if ln.count('"') % 2 != 0:
            raise ValueError(f"Aspas duplas desbalanceadas na linha Mermaid: {ln!r}")
        if "\\n" in ln:
            raise ValueError(f"Sequência literal '\\n' residual na linha Mermaid: {ln!r}")

    return result
