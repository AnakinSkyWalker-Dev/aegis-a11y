"""API HTTP do Aegis.

Endpoints principais:

* ``GET  /health``      - saude do servico.
* ``GET  /info``        - modelos, corpus e limites em uso.
* ``POST /audit``       - audita uma URL e devolve o relatorio.
* ``GET  /audits``      - lista os relatorios salvos.
* ``GET  /audits/{id}`` - le um relatorio.
* ``GET  /audits/{id}.html``  - relatorio HTML pronto para abrir no navegador.
* ``GET  /audits/{id}.sarif`` - relatorio SARIF (GitHub code scanning).
* ``GET  /corpus/search``    - busca no corpus normativo (util para demo).
* ``GET  /metrics``     - metricas em formato texto (Prometheus-like).
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from aegis.config import get_settings
from aegis.logging import configure_logging, get_logger
from aegis.models import AuditReport
from aegis.pipeline import Pipeline
from aegis.report.html import render_html_report
from aegis.report.sarif import to_sarif
from aegis.store import ReportStore

log = get_logger(__name__)

configure_logging(level="INFO")

app = FastAPI(
    title="Aegis A11Y API",
    version="0.1.0",
    description=("Auditoria de acessibilidade web (WCAG 2.2 AA) com IA verificada em evidencia."),
)

_pipeline: Pipeline | None = None
_store: ReportStore | None = None
_started_at = time.time()
_counter: dict[str, int] = {"audits": 0, "errors": 0}


def get_pipeline() -> Pipeline:
    """Pipeline compartilhado (construido na primeira uso)."""
    global _pipeline
    if _pipeline is None:
        settings = get_settings()
        _pipeline = Pipeline.build(settings, offline=settings.offline)
    return _pipeline


def get_store() -> ReportStore:
    """Loja de relatorios compartilhada."""
    global _store
    if _store is None:
        _store = ReportStore(get_settings().data_dir / "reports")
    return _store


class AuditRequest(BaseModel):
    """Corpo da requisicao de auditoria."""

    url: str = Field(description="URL a auditar", examples=["https://exemplo.com"])
    include_axe: bool = Field(default=True, description="Inclui as violacoes do axe-core")
    save: bool = Field(default=True, description="Persiste o relatorio em disco")


@app.get("/health")
def health() -> dict[str, Any]:
    """Saude do servico."""
    settings = get_settings()
    return {
        "status": "ok",
        "uptime_s": round(time.time() - _started_at, 1),
        "llm_configured": settings.has_live_llm(),
        "model": settings.llm_model,
        "offline": _pipeline.offline if _pipeline else False,
        "audits_run": _counter["audits"],
    }


@app.get("/info")
def info(pipeline: Annotated[Pipeline, Depends(get_pipeline)]) -> dict[str, Any]:
    """Informacoes de configuracao e corpus."""
    settings = pipeline.settings
    return {
        "model": {
            "provider": settings.llm_provider,
            "llm": settings.llm_model,
            "triage": settings.model_for("triage"),
            "investigate": settings.model_for("investigate"),
            "verify": settings.model_for("verify"),
            "judge": settings.judge_model,
            "base_url": settings.llm_base_url,
            "vision": settings.llm_vision,
            "embedding_provider": settings.embedding_provider,
            "reranker_provider": settings.reranker_provider,
        },
        "corpus": {
            "chunks": len(pipeline.retriever.chunks),
            "criteria": len({chunk.sc_id for chunk in pipeline.retriever.chunks if chunk.sc_id}),
        },
        "guardrails": {
            "confidence_min": settings.confidence_min,
            "max_candidates": settings.max_candidates,
        },
    }


@app.post("/audit", response_model=AuditReport)
def audit(
    request: AuditRequest,
    pipeline: Annotated[Pipeline, Depends(get_pipeline)],
    store: Annotated[ReportStore, Depends(get_store)],
) -> AuditReport:
    """Audita uma URL e devolve o relatorio completo."""
    _counter["audits"] += 1
    try:
        report = pipeline.audit_url(request.url)
    except Exception as exc:
        _counter["errors"] += 1
        log.error("api.audit_failed", url=request.url, error=str(exc))
        raise HTTPException(status_code=502, detail=f"Falha na auditoria: {exc}") from exc

    if not request.include_axe:
        # AuditStats e frozen: o relatorio e reconstruido, nunca mutado.
        report = report.model_copy(
            update={
                "findings": [f for f in report.findings if f.source != "axe"],
                "stats": report.stats.model_copy(update={"axe_violations": 0}),
            }
        )

    if request.save:
        store.save(report)
    return report


@app.get("/audits")
def list_audits(
    store: Annotated[ReportStore, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Lista os relatorios salvos."""
    reports = store.load_all(limit=limit)
    return {
        "total": len(reports),
        "items": [
            {
                "id": report.id,
                "url": report.url,
                "created_at": report.created_at.isoformat(),
                "findings": len(report.findings),
                "abstentions": len(report.abstentions),
                "cost_usd": report.stats.cost_usd,
            }
            for report in reports
        ],
    }


@app.get("/audits/{report_id}.html", response_class=HTMLResponse)
def get_audit_html(
    report_id: str,
    store: Annotated[ReportStore, Depends(get_store)],
) -> HTMLResponse:
    """Relatorio em HTML.

    Declarado **antes** de ``/audits/{report_id}``: o parametro de caminho
    casa com qualquer caractere alem da barra, entao a rota generica
    engoliria ``...html`` se viesse primeiro.
    """
    report = store.load(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Relatorio nao encontrado")
    return HTMLResponse(render_html_report(report))


@app.get("/audits/{report_id}.sarif")
def get_audit_sarif(
    report_id: str,
    store: Annotated[ReportStore, Depends(get_store)],
) -> dict[str, Any]:
    """Relatorio em SARIF 2.1.0."""
    report = store.load(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Relatorio nao encontrado")
    return to_sarif(report)


@app.get("/audits/{report_id}")
def get_audit(
    report_id: str,
    store: Annotated[ReportStore, Depends(get_store)],
) -> AuditReport:
    """Le um relatorio pelo id."""
    report = store.load(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Relatorio nao encontrado")
    return report


@app.get("/corpus/search")
def corpus_search(
    q: Annotated[str, Query(min_length=2, description="Consulta")],
    pipeline: Annotated[Pipeline, Depends(get_pipeline)],
    top_k: Annotated[int, Query(ge=1, le=20)] = 5,
) -> dict[str, Any]:
    """Busca no corpus normativo - util para inspecionar o RAG."""
    hits = pipeline.retriever.search(q, top_k=top_k)
    return {
        "query": q,
        "hits": [
            {
                "chunk_id": hit.chunk.id,
                "source": hit.chunk.source,
                "sc_id": hit.chunk.sc_id,
                "title": hit.chunk.title,
                "kind": hit.chunk.kind,
                "score": hit.score,
                "rerank_score": hit.rerank_score,
                "excerpt": hit.chunk.text[:400],
                "url": hit.chunk.url,
            }
            for hit in hits
        ],
    }


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    """Metricas simples em formato texto."""
    settings = get_settings()
    lines = [
        "# HELP aegis_audits_total Auditorias executadas.",
        "# TYPE aegis_audits_total counter",
        f"aegis_audits_total {_counter['audits']}",
        "# HELP aegis_errors_total Erros de auditoria.",
        "# TYPE aegis_errors_total counter",
        f"aegis_errors_total {_counter['errors']}",
        "# HELP aegis_uptime_seconds Tempo de atividade.",
        "# TYPE aegis_uptime_seconds gauge",
        f"aegis_uptime_seconds {round(time.time() - _started_at, 1)}",
        "# HELP aegis_corpus_chunks Chunks no corpus normativo.",
        "# TYPE aegis_corpus_chunks gauge",
        f"aegis_corpus_chunks {len(_pipeline.retriever.chunks) if _pipeline else 0}",
        "# HELP aegis_confidence_min Limiar de confianca do agente.",
        "# TYPE aegis_confidence_min gauge",
        f"aegis_confidence_min {settings.confidence_min}",
    ]
    return "\n".join(lines) + "\n"


@app.get("/")
def root() -> dict[str, Any]:
    """Raiz da API."""
    return {
        "name": "Aegis A11Y API",
        "version": "0.1.0",
        "docs": "/docs",
        "endpoints": [
            "POST /audit",
            "GET /audits",
            "GET /audits/{id}",
            "GET /audits/{id}.html",
            "GET /audits/{id}.sarif",
            "GET /corpus/search?q=",
            "GET /metrics",
        ],
    }
