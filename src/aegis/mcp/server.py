"""Servidor MCP do Aegis.

Expoe a auditoria de acessibilidade como **ferramentas MCP**, para que um
assistente de codigo (Claude Code, Cursor, Windsurf) possa:

* consultar a norma (WCAG 2.2) com citacao e link;
* auditar uma URL ou um arquivo HTML local;
* verificar um criterio especifico contra uma pagina;
* listar os criterios com nivel e titulo.

Isso transforma o Aegis em um *copiloto* de acessibilidade dentro do fluxo de
trabalho de quem escreve codigo - em vez de um relatorio gerado as vezes.

Uso::

    aegis mcp                      # stdio (padrao)
    aegis mcp --transport sse      # SSE
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from aegis.logging import configure_logging, get_logger
from aegis.models import AuditReport
from aegis.pipeline import Pipeline

# No transporte stdio o stdout e o canal do JSON-RPC: todo log vai para
# stderr, sob pena de o cliente interpretar a linha de log como mensagem e
# derrubar a conexao.
configure_logging(level="INFO", stream=sys.stderr)

log = get_logger(__name__)

INSTRUCTIONS = """
Servidor MCP do Aegis A11Y: auditoria de acessibilidade web (WCAG 2.2 AA) com IA.

Use `buscar_norma` para consultar o texto oficial da WCAG 2.2 antes de afirmar
qualquer coisa sobre conformidade. Use `auditar_url` ou `auditar_html` para
rodar a auditoria completa, que retorna achados com evidência verificável
(seletor CSS, HTML, trecho da norma) e registra abstenções quando a evidência
não é suficiente.
""".strip()

mcp_server = MCPServer(
    name="aegis-a11y",
    version="0.1.0",
    instructions=INSTRUCTIONS,
)

_pipeline: Pipeline | None = None


def _get_pipeline() -> Pipeline:
    """Pipeline compartilhado do servidor."""
    global _pipeline
    if _pipeline is None:
        _pipeline = Pipeline.build()
    return _pipeline


def _compact(report: AuditReport) -> dict[str, Any]:
    """Resume um relatorio para o formato MCP."""
    return {
        "id": report.id,
        "url": report.url,
        "title": report.title,
        "findings": [
            {
                "sc_id": finding.sc_id,
                "sc_title": finding.sc_title,
                "level": finding.level,
                "severity": finding.severity,
                "summary": finding.summary,
                "detail": finding.detail,
                "remediation": finding.remediation,
                "code_fix": finding.code_fix,
                "source": finding.source,
                "confidence": finding.confidence,
                "verified": finding.verified,
                "evidence": {
                    "selector": finding.evidence[0].selector if finding.evidence else "",
                    "html": finding.evidence[0].html_excerpt[:400] if finding.evidence else "",
                },
                "norma": [
                    {
                        "fonte": ref.source,
                        "sc_id": ref.sc_id,
                        "excerpt": ref.excerpt[:300],
                        "url": ref.url,
                    }
                    for ref in finding.normative_refs
                ],
            }
            for finding in report.findings
        ],
        "abstentions": [
            {
                "criterios": abstention.sc_candidates,
                "motivo": abstention.reason,
                "codigo": abstention.code.value if abstention.code else "",
                "confianca": abstention.confidence,
            }
            for abstention in report.abstentions
        ],
        "stats": report.stats.model_dump(),
    }


@mcp_server.tool(
    name="buscar_norma",
    description=(
        "Busca no corpus normativo oficial da WCAG 2.2 (texto normativo, Intent, "
        "metodologia WCAG-EM, padrões ARIA APG e legislação brasileira). "
        "Use antes de qualquer afirmação sobre conformidade."
    ),
)
def buscar_norma(
    consulta: Annotated[str, Field(description="O que você quer saber sobre a norma")],
    top_k: Annotated[int, Field(description="Quantos trechos retornar", ge=1, le=10)] = 4,
) -> dict[str, Any]:
    """Busca trechos normativos com citacao e link."""
    pipeline = _get_pipeline()
    hits = pipeline.retriever.search(consulta, top_k=top_k)
    return {
        "consulta": consulta,
        "resultados": [
            {
                "chunk_id": hit.chunk.id,
                "fonte": hit.chunk.source,
                "sc_id": hit.chunk.sc_id,
                "titulo": hit.chunk.title,
                "tipo": hit.chunk.kind,
                "score": hit.score,
                "excerpt": hit.chunk.text[:700],
                "url": hit.chunk.url,
            }
            for hit in hits
        ],
    }


@mcp_server.tool(
    name="listar_criterios",
    description="Lista os critérios de sucesso da WCAG 2.2 com número, título e nível.",
)
def listar_criterios(
    nivel: Annotated[str, Field(description="A, AA ou AAA (opcional)")] = "",
) -> dict[str, Any]:
    """Lista os criterios de sucesso disponiveis no corpus."""
    pipeline = _get_pipeline()
    seen: dict[str, dict[str, str | None]] = {}
    for chunk in pipeline.retriever.chunks:
        if not chunk.sc_id or chunk.sc_id in seen:
            continue
        if nivel and chunk.level and chunk.level.value.upper() != nivel.upper():
            continue
        seen[chunk.sc_id] = {
            "sc_id": chunk.sc_id,
            "titulo": chunk.title,
            "nivel": chunk.level.value if chunk.level else "",
            "url": chunk.url,
        }
    return {"total": len(seen), "criterios": [seen[key] for key in sorted(seen)]}


@mcp_server.tool(
    name="auditar_url",
    description=(
        "Audita uma página web e devolve os achados de acessibilidade com evidência "
        "verificável (seletor CSS, HTML, trecho normativo) e as abstenções."
    ),
)
def auditar_url(url: Annotated[str, Field(description="URL a auditar")]) -> dict[str, Any]:
    """Executa a auditoria completa de uma URL."""
    pipeline = _get_pipeline()
    try:
        report = pipeline.audit_url(url)
    except Exception as exc:
        return {"erro": f"Falha na auditoria de {url}: {exc}"}
    return _compact(report)


@mcp_server.tool(
    name="auditar_html",
    description="Audita um arquivo HTML local (caminho absoluto) e devolve os achados.",
)
def auditar_html(
    caminho: Annotated[str, Field(description="Caminho absoluto de um arquivo .html")],
) -> dict[str, Any]:
    """Audita um HTML local."""
    path = Path(caminho)
    if not path.exists():
        return {"erro": f"Arquivo não encontrado: {caminho}"}
    html = path.read_text(encoding="utf-8", errors="replace")
    pipeline = _get_pipeline()
    try:
        snapshot = pipeline.collector().capture_html_sync(html, url=path.as_uri())
    except Exception as exc:
        return {"erro": f"Falha ao auditar {caminho}: {exc}"}
    report = pipeline.audit_snapshot(snapshot)
    return _compact(report)


@mcp_server.tool(
    name="verificar_criterio",
    description=(
        "Verifica um critério de sucesso específico (ex.: '2.4.4') contra uma URL, "
        "devolvendo o veredito, a evidência e o trecho normativo aplicável."
    ),
)
def verificar_criterio(
    url: Annotated[str, Field(description="URL a verificar")],
    sc_id: Annotated[str, Field(description="Critério de sucesso, ex.: '2.4.4'")],
) -> dict[str, Any]:
    """Verifica um critério específico em uma página."""
    pipeline = _get_pipeline()
    hits = pipeline.retriever.search(
        f"WCAG {sc_id} requisito verificação evidência",
        top_k=4,
        sc_filter=[sc_id],
    )
    if not hits:
        hits = pipeline.retriever.search(f"WCAG {sc_id}", top_k=4)

    try:
        report = pipeline.audit_url(url)
    except Exception as exc:
        return {"erro": f"Falha na auditoria de {url}: {exc}"}

    related = [finding for finding in report.findings if finding.sc_id == sc_id]
    return {
        "url": url,
        "sc_id": sc_id,
        "norma": [
            {"fonte": hit.chunk.source, "excerpt": hit.chunk.text[:500], "url": hit.chunk.url}
            for hit in hits
        ],
        "achados": [finding.model_dump(mode="json") for finding in related],
        "abstencoes": [
            abstention.model_dump(mode="json")
            for abstention in report.abstentions
            if sc_id in abstention.sc_candidates
        ],
        "conclusao": (
            "violação detectada"
            if related
            else "nenhuma violação reportada (pode haver abstenção - confira)"
        ),
    }


@mcp_server.tool(
    name="resumir_relatorio",
    description="Resume um relatório de auditoria já salvo (JSON ou HTML).",
)
def resumir_relatorio(
    caminho: Annotated[str, Field(description="Caminho do relatório .json")],
) -> dict[str, Any]:
    """Resume um relatório salvo."""
    path = Path(caminho)
    if not path.exists():
        return {"erro": f"Arquivo não encontrado: {caminho}"}
    try:
        report = AuditReport.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return {"erro": f"JSON inválido: {exc}"}
    return _compact(report)


def run_server(*, transport: str = "stdio") -> None:
    """Sobe o servidor MCP."""
    log.info("mcp.starting", transport=transport)
    if transport == "sse":
        mcp_server.run(transport="sse")
    elif transport == "streamable-http":
        mcp_server.run(transport="streamable-http")
    else:
        mcp_server.run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover
    run_server()


__all__ = ["mcp_server", "run_server"]
