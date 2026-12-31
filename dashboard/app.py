"""Dashboard do Aegis (Streamlit).

Leve, sem build step e com as mesmas metricas do relatorio. Serve tanto para
demonstracao quanto para o uso diario de uma agencia.

Execucao::

    streamlit run dashboard/app.py
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import streamlit as st

with contextlib.suppress(Exception):
    # No Streamlit Cloud as configuracoes vem de Secrets (TOML); expoe como env
    # antes de o aegis.config carregar o Settings (que le AEGIS_*).
    for _key, _value in st.secrets.items():
        if isinstance(_value, (str, int, float, bool)):
            os.environ.setdefault(str(_key), str(_value))

REPO_ROOT = Path(__file__).resolve().parents[1]
for _path in (REPO_ROOT / "src", REPO_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from aegis.config import get_settings  # noqa: E402
from aegis.models import AuditReport, Finding  # noqa: E402
from aegis.pipeline import Pipeline  # noqa: E402
from aegis.rag.corpus import (  # noqa: E402
    corpus_stats,
    find_packaged_corpus,
    load_chunks,
)
from aegis.report.html import render_html_report  # noqa: E402
from aegis.report.sarif import to_sarif  # noqa: E402
from aegis.store import ReportStore  # noqa: E402

st.set_page_config(page_title="Aegis A11Y", page_icon="🛡️", layout="wide")

SEVERITY_ORDER = ["blocker", "critical", "serious", "moderate", "minor"]


def _cache_resource[F: Callable[..., Any]](fn: F) -> F:
    """Cache do Streamlit com decorador tipado (streamlit é opcional no CI)."""
    return cast(F, st.cache_resource(show_spinner=False)(fn))


@_cache_resource
def get_pipeline() -> Pipeline:
    """Pipeline compartilhado entre sessoes do Streamlit."""
    return Pipeline.build(get_settings())


@_cache_resource
def get_store() -> ReportStore:
    """Loja de relatorios compartilhada."""
    return ReportStore(get_settings().data_dir / "reports")


def _sidebar() -> None:
    """Barra lateral com as configuracoes ativas."""
    settings = get_settings()
    with st.sidebar:
        st.markdown("### ⚙️ Configuração")
        st.write("**LLM**", f"{settings.llm_provider} / {settings.llm_model}")
        st.write("**Triagem**", settings.model_for("triage"))
        st.write("**Investigação**", settings.model_for("investigate"))
        st.write("**Verificação**", settings.model_for("verify"))
        st.write("**Embeddings**", settings.embedding_provider)
        st.write("**Reranker**", settings.reranker_provider)
        st.write("**Limiar de confiança**", f"{settings.confidence_min:.2f}")
        st.caption(f"Base: `{settings.llm_base_url}`")


def _render_abstentions(report: AuditReport) -> None:
    """Mostra as abstenções e o sinal de parada de cada uma."""
    if not report.abstentions:
        return
    with st.expander(f"Abstenções ({len(report.abstentions)})", expanded=False):
        counts = report.abstention_counts
        if counts:
            resumo = ", ".join(f"{code}: {count}" for code, count in counts.items())
            st.caption(f"Sinais de parada: {resumo}")
        for item in report.abstentions:
            code = item.code.value if item.code else item.kind
            criterios = ", ".join(item.sc_candidates) or "-"
            st.markdown(f"**{code}** | SC {criterios} | confiança {item.confidence:.2f}")
            st.write(item.reason)


def _render_findings(report: AuditReport) -> None:
    """Desenha os achados de um relatorio."""
    if not report.findings:
        st.info(
            "Nenhum achado confirmado. Isso **não** significa conformidade: "
            "a auditoria cobre o que a automação e o agente conseguem observar, "
            "e a avaliação manual da WCAG-EM continua sendo necessária."
        )
        _render_abstentions(report)
        return

    by_severity: dict[str, list[Finding]] = {}
    for finding in report.findings:
        by_severity.setdefault(finding.severity, []).append(finding)

    metric_columns = st.columns(4)
    metric_columns[0].metric("Achados", len(report.findings))
    metric_columns[1].metric("Do agente", report.stats.findings_reported)
    metric_columns[2].metric("Abstenções", report.stats.abstentions)
    metric_columns[3].metric("Custo", f"${report.stats.cost_usd:.4f}")

    for severity in SEVERITY_ORDER:
        findings = by_severity.get(severity, [])
        if not findings:
            continue
        st.markdown(f"#### {severity.capitalize()} ({len(findings)})")
        for finding in findings:
            with st.expander(
                f"[{finding.sc_id} / {finding.level}] {finding.summary}",
                expanded=False,
            ):
                st.markdown(f"**Detalhe:** {finding.detail}")
                if finding.impact:
                    st.markdown(f"**Impacto:** {finding.impact}")
                st.markdown(f"**Correção:** {finding.remediation}")
                if finding.code_fix:
                    st.code(finding.code_fix, language="html")
                if finding.legal_note:
                    st.info(f"⚖️ {finding.legal_note}")
                st.caption(
                    f"Fonte: {'axe-core' if finding.source == 'axe' else 'agente'} · "
                    f"confiança {finding.confidence:.2f} · "
                    f"{'verificado' if finding.verified else 'não verificado'}"
                )
                if finding.evidence:
                    evidence = finding.evidence[0]
                    st.code(evidence.html_excerpt, language="html")
                    st.caption(f"Seletor: `{evidence.selector}`")
                for ref in finding.normative_refs:
                    st.caption(f"📘 {ref.source} SC {ref.sc_id or '-'}: {ref.excerpt[:220]}")

    _render_abstentions(report)


def main() -> None:
    """Interface principal do dashboard."""
    _sidebar()
    st.title("🛡️ Aegis A11Y")
    st.caption("Auditoria de acessibilidade web com IA verificada em evidência.")

    tabs = st.tabs(["Auditar", "Histórico", "Corpus", "Sobre"])

    with tabs[0]:
        url = st.text_input(
            "URL para auditar",
            placeholder="https://exemplo.com",
            help="A auditoria captura a página, roda o axe-core e o agente com verificação.",
        )
        include_axe = st.checkbox("Incluir achados do axe-core", value=True)
        if st.button("Auditar", type="primary") and url:
            with st.spinner("Auditando... (captura + axe-core + agente)"):
                try:
                    pipeline = get_pipeline()
                    report = pipeline.audit_url(url)
                    if not include_axe:
                        report.findings = [f for f in report.findings if f.source != "axe"]
                    get_store().save(report)
                except Exception as exc:
                    st.error(f"Falha na auditoria: {exc}")
                    st.stop()
            st.success(f"Auditoria concluída em {report.stats.duration_ms / 1000:.1f}s")
            _render_findings(report)

    with tabs[1]:
        reports = get_store().load_all(limit=25)
        if not reports:
            st.caption("Nenhuma auditoria salva ainda.")
        for report in reports:
            with st.expander(f"{report.created_at:%d/%m/%Y %H:%M} — {report.url}"):
                _render_findings(report)
                download_columns = st.columns(3)
                download_columns[0].download_button(
                    "Baixar JSON",
                    report.model_dump_json(indent=2),
                    file_name=f"{report.id}.json",
                    mime="application/json",
                    key=f"json-{report.id}",
                )
                download_columns[1].download_button(
                    "Baixar HTML",
                    render_html_report(report),
                    file_name=f"{report.id}.html",
                    mime="text/html",
                    key=f"html-{report.id}",
                )
                download_columns[2].download_button(
                    "Baixar SARIF",
                    json.dumps(to_sarif(report), ensure_ascii=False, indent=2),
                    file_name=f"{report.id}.sarif",
                    mime="application/sarif+json",
                    key=f"sarif-{report.id}",
                )

    with tabs[2]:
        settings = get_settings()
        corpus_file = settings.data_dir / "corpus" / "corpus.jsonl"
        if not corpus_file.exists():
            corpus_file = find_packaged_corpus() or corpus_file
        if corpus_file.exists():
            stats = corpus_stats(load_chunks(corpus_file))
            corpus_columns = st.columns(4)
            corpus_columns[0].metric("Chunks", stats["total"])
            corpus_columns[1].metric("Critérios únicos", stats["unique_sc"])
            corpus_columns[2].metric("Fontes", len(stats["by_source"]))
            corpus_columns[3].metric("Tipos", len(stats["by_kind"]))
            st.json(stats)
        else:
            st.warning("Corpus ausente. Rode `aegis corpus build`.")

        query = st.text_input("Buscar no corpus normativo", placeholder="link purpose in context")
        if query and st.button("Buscar"):
            pipeline = get_pipeline()
            hits = pipeline.retriever.search(query, top_k=5)
            for hit in hits:
                st.markdown(
                    f"**{hit.chunk.source} · SC {hit.chunk.sc_id or '-'}** — {hit.chunk.title}"
                )
                st.caption(f"score {hit.score} · tipo {hit.chunk.kind}")
                st.write(hit.chunk.text[:500])
                if hit.chunk.url:
                    st.caption(hit.chunk.url)

    with tabs[3]:
        st.markdown(
            """
O **Aegis** audita acessibilidade web (WCAG 2.2 AA) e cobre o gap deixado pela
automação. O `axe-core` encontra cerca de **57%** dos problemas reais; o Aegis
ataca os **43%** restantes com um agente multimodal que **só publica achado com
evidência verificável** e **abstém** quando a evidência não sustenta a conclusão.

- Pipeline: captura → axe-core → RAG normativo → triagem → investigação →
  verificação cética → decisão com guardrails.
- Corpus: WCAG 2.2 (texto normativo + Intent + Test Rules), WCAG-EM, ARIA APG
  e legislação brasileira.
- Métricas: precision/recall por critério, taxa de abstenção, taxa de alucinação,
  ECE, custo e latência por página.
"""
        )
        st.info(
            "O Aegis é um **copiloto**: ele não substitui a avaliação manual da "
            "WCAG-EM nem emite certificação de conformidade."
        )


if __name__ == "__main__":
    main()
