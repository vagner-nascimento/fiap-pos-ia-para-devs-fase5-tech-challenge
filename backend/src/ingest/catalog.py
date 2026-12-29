from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProtocolDocument:
    """Metadados oficiais de cada PDF protocolo da base de conhecimento."""

    doc_id: str
    filename: str
    title: str
    institution: str
    year: int | None
    version: str
    source_url: str | None = None


PROTOCOL_CATALOG: tuple[ProtocolDocument, ...] = (
    ProtocolDocument(
        doc_id="MS_PRENATAL_BAIXO_RISCO_2013",
        filename="atencao_pre_natal_baixo_risco.pdf",
        title="Atenção ao Pré-Natal de Baixo Risco (Caderno de Atenção Básica nº 32)",
        institution="Ministério da Saúde",
        year=2013,
        version="1.0",
        source_url="https://bvsms.saude.gov.br/bvs/publicacoes/cadernos_atencao_basica_32_prenatal.pdf",
    ),
    ProtocolDocument(
        doc_id="MS_ALTO_RISCO_2022",
        filename="manual_gestacao_alto_risco.pdf",
        title="Manual de Gestação de Alto Risco",
        institution="Ministério da Saúde",
        year=2022,
        version="1.0",
        source_url="https://bvsms.saude.gov.br/bvs/publicacoes/manual_gestacao_alto_risco.pdf",
    ),
    ProtocolDocument(
        doc_id="MS_CADERNETA_GESTANTE",
        filename="Caderneta brasileira da gestante.pdf",
        title="Caderneta Brasileira da Gestante",
        institution="Ministério da Saúde",
        year=None,
        version="1.0",
        source_url="https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/s/saude-da-mulher/saude-materna",
    ),
)

CATALOG_BY_ID: dict[str, ProtocolDocument] = {doc.doc_id: doc for doc in PROTOCOL_CATALOG}


def resolve_pdf_paths(data_dir: Path) -> list[tuple[ProtocolDocument, Path]]:
    """Retorna pares (documento, caminho) existentes no diretório de dados."""
    resolved: list[tuple[ProtocolDocument, Path]] = []
    for doc in PROTOCOL_CATALOG:
        path = data_dir / doc.filename
        if path.exists():
            resolved.append((doc, path))
    return resolved
