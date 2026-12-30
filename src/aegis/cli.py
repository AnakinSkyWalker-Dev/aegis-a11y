"""CLI do Aegis.

Comandos:

* ``aegis doctor``   - verifica o ambiente (chaves, corpus, navegador).
* ``aegis corpus``   - constroi o corpus normativo a partir das fontes da W3C.
* ``aegis audit``    - audita uma URL e gera os relatorios.
* ``aegis eval``     - roda o harness de avaliacao (e o gate de CI).
* ``aegis serve``    - sobe a API.
* ``aegis mcp``      - sobe o servidor MCP.
"""

from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from aegis.config import Settings, get_settings
from aegis.logging import configure_logging, get_logger
from aegis.models import AuditReport

console = Console()
log = get_logger(__name__)

app = typer.Typer(
    name="aegis",
    help="Auditor de acessibilidade web com IA verificada em evidência.",
    no_args_is_help=True,
    add_completion=False,
)
corpus_app = typer.Typer(help="Corpus normativo.", no_args_is_help=True)
app.add_typer(corpus_app, name="corpus")


@app.command()
def doctor() -> None:
    """Verifica o ambiente: credenciais, corpus, navegador e índice."""
    configure_logging(level="WARNING")
    settings = get_settings()

    table = Table(title="Aegis - diagnóstico do ambiente", show_lines=False)
    table.add_column("Item", style="cyan")
    table.add_column("Estado")
    table.add_column("Detalhe")

    def row(item: str, ok: bool, detail: str) -> None:
        table.add_row(item, "[green]OK[/green]" if ok else "[yellow]FALTA[/yellow]", detail)

    if settings.llm_provider == "ollama":
        ok, detail = _probe_ollama(settings)
        row("LLM local (Ollama)", ok, detail)
    else:
        row(
            "Chave de LLM",
            settings.has_live_llm(),
            f"AEGIS_LLM_API_KEY ({'configurada' if settings.has_live_llm() else 'vazia'})",
        )
    row(
        "Chave do judge",
        bool(settings.judge_api_key),
        f"AEGIS_JUDGE_API_KEY ({settings.judge_model})",
    )
    row(
        "Chave do reranker",
        bool(settings.reranker_api_key),
        f"AEGIS_RERANKER_API_KEY ({settings.reranker_provider})",
    )
    row(
        "Embeddings",
        settings.embedding_provider != "cohere" or bool(settings.reranker_api_key),
        (
            f"{settings.embedding_provider} / {settings.embedding_model}"
            if settings.embedding_provider != "cohere" or settings.reranker_api_key
            else f"{settings.embedding_provider} sem credencial: só BM25 (degradado)"
        ),
    )

    from aegis.rag.corpus import find_packaged_corpus

    corpus_file = settings.data_dir / "corpus" / "corpus.jsonl"
    packaged_corpus = find_packaged_corpus()
    if corpus_file.exists():
        corpus_ok, corpus_detail = True, str(corpus_file)
    elif packaged_corpus is not None:
        corpus_ok = True
        corpus_detail = f"{packaged_corpus} (empacotado; será copiado no primeiro uso)"
    else:
        corpus_ok, corpus_detail = False, str(corpus_file)
    row("Corpus", corpus_ok, corpus_detail)

    index_dir = settings.data_dir / "index"
    row("Índice", (index_dir / "chunks.jsonl").exists(), str(index_dir))

    browsers = _playwright_browsers_dir()
    row("Playwright", browsers.exists(), str(browsers))

    console.print(table)
    if not corpus_ok:
        console.print(
            "[dim]Dica: rode `aegis corpus build` uma vez para materializar o corpus "
            "normativo localmente.[/dim]"
        )


@corpus_app.command("build")
def corpus_build(
    rebuild: Annotated[bool, typer.Option("--rebuild", help="Recria o corpus do zero.")] = False,
    no_understanding: Annotated[
        bool, typer.Option("--no-understanding", help="Pula as páginas Understanding.")
    ] = False,
) -> None:
    """Constrói o corpus normativo (WCAG 2.2 + WCAG-EM + APG + lei brasileira)."""
    from aegis.rag.corpus import CorpusBuilder, corpus_stats, save_chunks

    settings = get_settings()
    corpus_file = settings.data_dir / "corpus" / "corpus.jsonl"
    if corpus_file.exists() and not rebuild:
        console.print(
            f"[yellow]Corpus já existe em {corpus_file}. Use --rebuild para recriar.[/yellow]"
        )
        return

    console.print("[cyan]Construindo corpus normativo...[/cyan] (leva ~2 min)")
    builder = CorpusBuilder(include_understanding=not no_understanding)
    try:
        chunks = builder.build()
    finally:
        builder.close()

    save_chunks(chunks, corpus_file)
    stats = corpus_stats(chunks)
    console.print(Panel(f"[bold]{stats['total']}[/bold] chunks salvos em {corpus_file}"))
    console.print(f"Por fonte: {stats['by_source']}")
    console.print(f"Por tipo: {stats['by_kind']}")
    console.print(f"Critérios únicos: {stats['unique_sc']}")


@corpus_app.command("stats")
def corpus_stats_cmd() -> None:
    """Mostra as estatísticas do corpus local."""
    from aegis.rag.corpus import corpus_stats, find_packaged_corpus, load_chunks

    settings = get_settings()
    corpus_file = settings.data_dir / "corpus" / "corpus.jsonl"
    if not corpus_file.exists():
        packaged = find_packaged_corpus()
        if packaged is not None:
            corpus_file = packaged
    if not corpus_file.exists():
        console.print("[yellow]Corpus ausente. Rode `aegis corpus build`.[/yellow]")
        raise typer.Exit(code=1)
    stats = corpus_stats(load_chunks(corpus_file))
    console.print(json.dumps(stats, ensure_ascii=False, indent=2))


@app.command()
def audit(
    url: Annotated[str, typer.Argument(help="URL a auditar.")],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Diretório de saída dos artefatos.")
    ] = None,
    html: Annotated[bool, typer.Option("--html", help="Gera relatório HTML.")] = True,
    sarif: Annotated[bool, typer.Option("--sarif", help="Gera relatório SARIF.")] = False,
    offline: Annotated[
        bool, typer.Option("--offline", help="Roda sem LLM (backend determinístico).")
    ] = False,
) -> None:
    """Audita uma URL e grava os relatórios."""
    from aegis.pipeline import Pipeline
    from aegis.report.html import render_html_report
    from aegis.report.sarif import to_sarif

    settings = get_settings()
    console.print(f"[cyan]Auditando {url}...[/cyan]")
    pipeline = Pipeline.build(settings, offline=offline)
    try:
        report = pipeline.audit_url(url)
    finally:
        pipeline.close()

    out_dir = output or (settings.data_dir / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / f"{report.id}.json"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    console.print(f"[green]JSON:[/green] {json_path}")

    if html:
        html_path = out_dir / f"{report.id}.html"
        render_html_report(report, output=html_path)
        console.print(f"[green]HTML:[/green] {html_path}")

    if sarif:
        sarif_path = out_dir / f"{report.id}.sarif"
        sarif_path.write_text(
            json.dumps(to_sarif(report), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        console.print(f"[green]SARIF:[/green] {sarif_path}")

    _print_report_summary(report)


@app.command("eval")
def evaluate(
    suite: Annotated[str, typer.Option("--suite", help="Suíte de avaliação.")] = "golden",
    limit: Annotated[int | None, typer.Option("--limit", help="Limita os casos.")] = None,
    ids: Annotated[
        str,
        typer.Option("--ids", help="Ids de casos específicos, separados por vírgula."),
    ] = "",
    offline: Annotated[
        bool, typer.Option("--offline", help="Roda sem chamar o LLM (smoke test).")
    ] = False,
    judge: Annotated[
        bool,
        typer.Option(
            "--judge", help="Nota a qualidade dos achados com um LLM de outro fornecedor."
        ),
    ] = False,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Salva o relatório JSON.")
    ] = None,
    fail_under: Annotated[
        float | None, typer.Option("--fail-under", help="Falha se a métrica ficar abaixo.")
    ] = None,
) -> None:
    """Roda o harness de avaliação contra o conjunto golden."""
    from evals.run_eval import run_suite

    selected = [item.strip() for item in ids.split(",") if item.strip()]
    console.print(f"[cyan]Rodando suite '{suite}'...[/cyan]")
    report = run_suite(
        suite=suite,
        limit=limit,
        offline=offline,
        judge=judge,
        case_ids=selected or None,
    )

    table = Table(title=f"Métricas - {suite}")
    table.add_column("Métrica")
    table.add_column("Valor", justify="right")
    table.add_column("Limiar", justify="right")
    table.add_column("Estado")
    for metric in report.metrics:
        state = (
            "[green]OK[/green]"
            if metric.passed is None
            else ("[green]OK[/green]" if metric.passed else "[red]FALHOU[/red]")
        )
        table.add_row(
            metric.name,
            f"{metric.value:.4f}",
            "-" if metric.threshold is None else f"{metric.threshold:.4f}",
            state,
        )
    console.print(table)
    console.print(f"Casos avaliados: {report.n_cases_evaluated}/{report.n_cases}")

    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        console.print(f"[green]Relatório:[/green] {output}")

    failed = [metric for metric in report.metrics if metric.passed is False]
    if failed or (
        fail_under is not None and report.metrics and report.metrics[0].value < fail_under
    ):
        raise typer.Exit(code=1)


# "evaluate" continua valendo: os dois nomes rodam o mesmo comando.
app.command("evaluate")(evaluate)


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port")] = 8000,
) -> None:
    """Sobe a API HTTP."""
    import uvicorn

    console.print(f"[green]API:[/green] http://{host}:{port}/docs")
    uvicorn.run("aegis.api.app:app", host=host, port=port, log_level="info")


@app.command()
def mcp(
    transport: Annotated[str, typer.Option("--transport", help="stdio | sse")] = "stdio",
) -> None:
    """Sobe o servidor MCP do Aegis."""
    from aegis.mcp.server import run_server

    # No transporte stdio o stdout e o canal do JSON-RPC: o aviso vai para
    # stderr, senao o cliente tenta interpretar a linha como mensagem e
    # derruba a conexao.
    typer.echo(f"MCP ({transport})", err=True)
    run_server(transport=transport)


def _playwright_browsers_dir() -> Path:
    """Diretório de browsers do Playwright conforme o sistema operacional."""
    override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if override:
        return Path(override)
    home = Path.home()
    system = platform.system()
    if system == "Windows":
        return home / "AppData" / "Local" / "ms-playwright"
    if system == "Darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    return home / ".cache" / "ms-playwright"


def _probe_ollama(settings: Settings) -> tuple[bool, str]:
    """Verifica o daemon do Ollama e as capacidades do modelo configurado."""
    import httpx

    base_url = settings.llm_base_url.rstrip("/")
    model = settings.llm_model
    try:
        version = httpx.get(f"{base_url}/api/version", timeout=5.0)
        version.raise_for_status()
        tags = httpx.get(f"{base_url}/api/tags", timeout=5.0)
        tags.raise_for_status()
        installed = [item["name"] for item in tags.json().get("models", [])]
        detail = f"{model} | daemon {version.json().get('version', '?')} | {len(installed)} modelos"
        if model and model not in installed:
            detail += f" | ATENÇÃO: '{model}' não está instalado"
        return model in installed, detail
    except Exception as exc:
        return False, f"{base_url} não respondeu ({exc})"


def _print_report_summary(report: AuditReport) -> None:
    """Imprime um resumo do relatório no terminal."""
    table = Table(title=f"Resumo - {report.url}")
    table.add_column("Métrica")
    table.add_column("Valor", justify="right")
    stats = report.stats
    table.add_row("Achados", str(len(report.findings)))
    table.add_row("axe-core", str(stats.axe_violations))
    table.add_row("Agente", str(stats.findings_reported))
    table.add_row("Abstenções", str(stats.abstentions))
    table.add_row("Refutados", str(stats.refutations))
    table.add_row("Chamadas LLM", str(stats.llm_calls))
    table.add_row("Tokens", f"{stats.tokens_in} in / {stats.tokens_out} out")
    table.add_row("Custo", f"${stats.cost_usd:.4f}")
    table.add_row("Duração", f"{stats.duration_ms / 1000:.1f}s")
    console.print(table)


def main() -> None:  # pragma: no cover - ponto de entrada
    """Ponto de entrada do console script."""
    try:
        app()
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":  # pragma: no cover
    main()
