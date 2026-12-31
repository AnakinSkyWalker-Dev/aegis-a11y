"""Harness de avaliacao do Aegis.

Executa o conjunto golden contra o pipeline completo e devolve metricas
comparaveis. Roda em dois modos:

* ``live``   - LLM real (padrao). Mede o sistema como ele sera usado.
* ``offline`` - backend deterministico. Serve para o *gate de CI*: garante
  que o pipeline inteiro continua executando sem regressao estrutural, sem
  gastar tokens e sem depender de credencial.

Uso::

    python -m evals.run_eval --suite golden --limit 20
    python -m evals.run_eval --suite golden --offline --json out.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aegis.config import Settings, get_settings  # noqa: E402
from aegis.logging import configure_logging, get_logger  # noqa: E402
from aegis.models import EvalCase, EvalReport  # noqa: E402
from evals.dataset import load_cases  # noqa: E402
from evals.metrics import (  # noqa: E402
    CaseOutcome,
    compute_metrics,
    outcome_from_report,
    per_criterion_metrics,
)

log = get_logger(__name__)

DEFAULT_THRESHOLDS: dict[str, float] = {
    "precision_por_criterio": 0.80,
    "recall_por_criterio": 0.60,
    "taxa_de_falso_positivo": 0.15,
    "taxa_de_alucinacao": 0.05,
    "falhas_tecnicas": 0.0,
    "erros_de_execucao": 0.0,
}

# No modo offline o LLM e um backend deterministico: as metricas de
# qualidade nao tem significado (o "modelo" nao sabe nada de acessibilidade).
# O que o gate offline garante e a **estrutura**: o pipeline inteiro executa
# sem erro e sem regressao de plumbing. Exigir precision 0,80 de um backend
# falso seria um gate que nunca passa - ou pior, um gate que passa porque
# foi desligado.
STRUCTURAL_THRESHOLDS: dict[str, float] = {
    "falhas_tecnicas": 0.0,
    "erros_de_execucao": 0.0,
}


def suite_directory(suite: str) -> Path:
    """Diretorio de uma suite de avaliacao (funciona no repo e no wheel)."""
    return Path(__file__).resolve().parent / "datasets" / suite


def load_suite(suite: str) -> list[EvalCase]:
    """Carrega todos os casos de uma suite."""
    directory = suite_directory(suite)
    if not directory.exists():
        raise FileNotFoundError(f"suíte inexistente: {directory}")
    cases: list[EvalCase] = []
    for path in sorted(directory.glob("*.jsonl")):
        cases.extend(load_cases(path))
    return cases


def run_suite(
    *,
    suite: str = "golden",
    limit: int | None = None,
    offline: bool = False,
    thresholds: dict[str, float] | None = None,
    settings: Settings | None = None,
    judge: bool = False,
    case_ids: list[str] | None = None,
) -> EvalReport:
    """Executa a suite e devolve o relatorio de avaliacao."""
    from aegis.pipeline import Pipeline

    configure_logging(level="INFO")
    settings = settings or get_settings()
    cases = load_suite(suite)
    if case_ids:
        wanted = set(case_ids)
        cases = [case for case in cases if case.id in wanted]
        missing = wanted - {case.id for case in cases}
        if missing:
            raise KeyError(f"casos inexistentes na suíte '{suite}': {sorted(missing)}")
    if limit:
        cases = cases[:limit]

    log.info("eval.start", suite=suite, n_cases=len(cases), offline=offline)
    started = time.perf_counter()

    pipeline = Pipeline.build(settings, offline=offline)
    outcomes: list[CaseOutcome] = []
    errors: list[str] = []
    abstention_codes: dict[str, int] = {}
    agent_findings: list[Any] = []

    try:
        collector = pipeline.collector()
        for case in cases:
            try:
                if case.page_html:
                    import asyncio

                    snapshot = asyncio.run(collector.capture_html(case.page_html, url=case.url))
                else:
                    snapshot = collector.capture_sync(case.url)
                audit_report = pipeline.audit_snapshot(snapshot)
                for abstention in audit_report.abstentions:
                    key = abstention.code.value if abstention.code else "unspecified"
                    abstention_codes[key] = abstention_codes.get(key, 0) + 1
                outcome = outcome_from_report(case, audit_report, page_html=case.page_html or "")
                outcomes.append(outcome)
                if outcome.error:
                    # Falha tecnica do provider: o caso nao produziu medicao
                    # valida e entra na lista de erros, em vez de virar
                    # "abstencao" do agente.
                    errors.append(f"{case.id}: {outcome.error}")
                agent_findings.extend(
                    finding for finding in audit_report.findings if finding.source == "agent"
                )
                log.info(
                    "eval.case",
                    case=case.id,
                    expected=case.expected_sc_ids,
                    detected=outcome.agent_sc_ids,
                    abstentions=outcome.abstentions,
                    technical_failures=outcome.technical_failures,
                    cost=outcome.cost_usd,
                )
            except Exception as exc:  # pragma: no cover - falha por caso
                log.error("eval.case_failed", case=case.id, error=str(exc))
                errors.append(f"{case.id}: {exc}")
                outcomes.append(
                    CaseOutcome(
                        case_id=case.id,
                        expected_sc_ids=case.expected_sc_ids,
                        detected_sc_ids=[],
                        agent_sc_ids=[],
                        axe_sc_ids=[],
                        abstentions=0,
                        n_findings=0,
                        hallucinated=0,
                        cost_usd=0.0,
                        duration_ms=0,
                        llm_calls=0,
                        error=str(exc),
                    )
                )
    finally:
        pipeline.close()

    duration_ms = int((time.perf_counter() - started) * 1000)
    if thresholds is None:
        thresholds = STRUCTURAL_THRESHOLDS if offline else DEFAULT_THRESHOLDS
    metrics = compute_metrics(outcomes, thresholds=thresholds)

    judge_summary: dict[str, Any] = {}
    if judge and agent_findings:
        judge_summary = _run_judge(settings, agent_findings)

    eval_report = EvalReport(
        suite=suite,
        model_system=settings.llm_model,
        model_judge=settings.judge_model if judge else "",
        n_cases=len(cases),
        n_cases_evaluated=sum(1 for outcome in outcomes if not outcome.error),
        metrics=metrics,
        per_criterion=per_criterion_metrics(outcomes),
        abstention_codes=dict(sorted(abstention_codes.items())),
        errors=errors,
        duration_ms=duration_ms,
        mode="offline" if offline else "live",
        judge_summary=judge_summary,
    )
    log.info("eval.done", suite=suite, duration_ms=duration_ms, errors=len(errors))
    return eval_report


def _run_judge(settings: Settings, findings: list[Any]) -> dict[str, Any]:
    """Avalia a qualidade textual dos achados com um LLM de outro fornecedor.

    O judge roda em um fornecedor **diferente** do sistema sob teste: a
    literatura recomenda isso para reduzir o vies de familia do
    LLM-as-a-judge. Sem credencial, o judge e pulado e o motivo fica
    registrado - silencio seria pior.
    """
    from aegis.llm.client import build_client
    from evals.judge import judge_findings

    if not settings.judge_api_key:
        log.warning("judge.skipped", reason="AEGIS_JUDGE_API_KEY ausente")
        return {"skipped": True, "reason": "AEGIS_JUDGE_API_KEY ausente"}

    try:
        client = build_client(
            api_key=settings.judge_api_key,
            base_url=settings.judge_base_url,
            provider=settings.judge_provider,
            timeout=float(settings.llm_timeout),
        )
    except Exception as exc:
        log.warning("judge.skipped", reason=str(exc))
        return {"skipped": True, "reason": str(exc)}

    try:
        summary = judge_findings(
            findings,
            client=client,
            model=settings.judge_model,
            max_tokens=settings.llm_max_tokens_judge,
            batch_size=settings.judge_batch_size,
        )
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()
    log.info("judge.done", n_findings=summary.n_findings, means=summary.means)
    return summary.to_dict()


def main() -> int:
    """Ponto de entrada de linha de comando."""
    parser = argparse.ArgumentParser(description="Harness de avaliacao do Aegis.")
    parser.add_argument("--suite", default="golden")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--ids",
        default="",
        help="Ids de casos específicos, separados por vírgula (ex.: clean_landing,synth_img_missing_alt).",
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="Sai com código 1 se alguma métrica ficar abaixo do limiar.",
    )
    args = parser.parse_args()

    selected = [item.strip() for item in args.ids.split(",") if item.strip()]
    report = run_suite(
        suite=args.suite,
        limit=args.limit,
        offline=args.offline,
        judge=args.judge,
        case_ids=selected or None,
    )
    print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    failed = [metric for metric in report.metrics if metric.passed is False]
    if failed and args.fail_on_regression:
        for metric in failed:
            print(
                f"FALHOU: {metric.name} = {metric.value:.4f} (limiar {metric.threshold})",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
