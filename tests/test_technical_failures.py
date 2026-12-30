"""Falha tecnica de provider nao e abencao epistemica.

Regressao real: quando a cota do provider estoura (HTTP 429), a chamada do
modelo falha, o agente nao produz achado e o harness contabilizava o caso como
*abstencao*. O resultado media a rede, nao o agente: o recall despencava e a
taxa de abstencia disparava sem que ninguem tivesse decidido se abster.

Estes testes fixam a separacao: falha tecnica vira **erro de execucao** e sai
das metricas de qualidade.
"""

from __future__ import annotations

from evals.metrics import compute_metrics, outcome_from_report

from aegis.models import Abstention, AuditReport, AuditStats, EvalCase


def _case() -> EvalCase:
    return EvalCase(
        id="caso",
        suite="golden",
        kind="synthetic",
        url="https://exemplo.local/caso",
        page_html="<html lang='pt-BR'><body><img src='a.jpg'></body></html>",
        injected=["img_missing_alt"],
        expected_sc_ids=["1.1.1"],
    )


def _report(abstentions: list[Abstention]) -> AuditReport:
    return AuditReport(
        id="r1",
        url="https://exemplo.local/caso",
        abstentions=abstentions,
        stats=AuditStats(abstentions=len(abstentions)),
    )


def test_abstencao_epistemica_nao_e_erro() -> None:
    outcome = outcome_from_report(
        _case(),
        _report(
            [
                Abstention(
                    sc_candidates=["1.1.1"],
                    reason="Investigacao concluiu que o criterio nao e violado.",
                    confidence=0.8,
                )
            ]
        ),
    )
    assert outcome.error == ""
    assert outcome.abstentions == 1
    assert outcome.technical_failures == 0


def test_falha_tecnica_vira_erro_de_execucao() -> None:
    outcome = outcome_from_report(
        _case(),
        _report(
            [
                Abstention(
                    kind="technical",
                    sc_candidates=["1.1.1"],
                    reason="Falha tecnica na investigacao: 429 quota exceeded",
                    confidence=0.0,
                )
            ]
        ),
    )
    assert outcome.technical_failures == 1
    assert outcome.abstentions == 0
    assert "falha técnica" in outcome.error


def test_caso_com_falha_tecnica_sai_das_metricas_de_qualidade() -> None:
    outcome = outcome_from_report(
        _case(),
        _report(
            [
                Abstention(
                    kind="technical",
                    sc_candidates=["1.1.1"],
                    reason="Falha tecnica na investigacao: 429",
                    confidence=0.0,
                )
            ]
        ),
    )
    metrics = {metric.name: metric for metric in compute_metrics([outcome])}
    # A qualidade nao e medida: o caso nao produz achado valido.
    assert "precision_por_criterio" not in metrics or metrics["precision_por_criterio"].value == 0.0
    assert metrics["erros_de_execucao"].value == 1.0
    assert metrics["falhas_tecnicas"].value == 1.0


def test_falha_tecnica_falha_o_gate() -> None:
    outcome = outcome_from_report(
        _case(),
        _report(
            [
                Abstention(
                    kind="technical",
                    sc_candidates=["1.1.1"],
                    reason="timeout",
                    confidence=0.0,
                )
            ]
        ),
    )
    metrics = {
        metric.name: metric
        for metric in compute_metrics([outcome], thresholds={"falhas_tecnicas": 0.0})
    }
    assert metrics["falhas_tecnicas"].passed is False


def test_taxa_de_abstencao_ignora_falha_tecnica() -> None:
    outcome = outcome_from_report(
        _case(),
        _report(
            [
                Abstention(
                    kind="technical",
                    sc_candidates=["1.1.1"],
                    reason="429",
                    confidence=0.0,
                )
            ]
        ),
    )
    metrics = {metric.name: metric for metric in compute_metrics([outcome])}
    assert metrics["taxa_de_abstencao"].value == 0.0
