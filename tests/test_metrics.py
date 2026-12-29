"""Testes das metricas do harness de avaliacao."""

from __future__ import annotations

from evals.metrics import CaseOutcome, compute_metrics, expected_calibration_error


def _outcome(
    case_id: str,
    expected: list[str],
    detected: list[str],
    *,
    abstentions: int = 0,
    hallucinated: int = 0,
    confidence: float = 0.9,
    error: str = "",
) -> CaseOutcome:
    return CaseOutcome(
        case_id=case_id,
        expected_sc_ids=expected,
        detected_sc_ids=detected,
        agent_sc_ids=detected,
        axe_sc_ids=[],
        abstentions=abstentions,
        n_findings=len(detected),
        hallucinated=hallucinated,
        cost_usd=0.01,
        duration_ms=1000,
        llm_calls=3,
        error=error,
        confidences=[(confidence, detected == expected)] * len(detected),
    )


def test_precision_e_recall_perfeitas() -> None:
    outcomes = [
        _outcome("a", ["1.1.1"], ["1.1.1"]),
        _outcome("b", ["2.4.4"], ["2.4.4"]),
        _outcome("c", [], []),
    ]
    metrics = {metric.name: metric.value for metric in compute_metrics(outcomes)}
    assert metrics["precision_por_criterio"] == 1.0
    assert metrics["recall_por_criterio"] == 1.0
    assert metrics["f1_por_criterio"] == 1.0
    assert metrics["taxa_de_falso_positivo"] == 0.0


def test_falso_positivo_conta_na_metrica() -> None:
    outcomes = [_outcome("limpo", [], ["2.4.4"])]
    metrics = {metric.name: metric.value for metric in compute_metrics(outcomes)}
    assert metrics["taxa_de_falso_positivo"] == 1.0
    assert metrics["precision_por_criterio"] == 0.0


def test_abstencao_reduz_recall_sem_contar_como_fp() -> None:
    outcomes = [_outcome("a", ["1.1.1"], [], abstentions=1)]
    metrics = {metric.name: metric.value for metric in compute_metrics(outcomes)}
    assert metrics["recall_por_criterio"] == 0.0
    assert metrics["taxa_de_abstencao"] == 1.0
    assert metrics["taxa_de_falso_positivo"] == 0.0


def test_alucinacao_medida_sobre_achados() -> None:
    outcomes = [_outcome("a", ["1.1.1"], ["1.1.1"], hallucinated=1)]
    metrics = {metric.name: metric.value for metric in compute_metrics(outcomes)}
    assert metrics["taxa_de_alucinacao"] == 1.0


def test_ece_zero_quando_confianca_e_perfeita() -> None:
    outcomes = [_outcome("a", ["1.1.1"], ["1.1.1"], confidence=1.0)]
    assert expected_calibration_error(outcomes) == 0.0


def test_ece_alto_quando_confianca_contradiz_acerto() -> None:
    outcomes = [_outcome("a", ["1.1.1"], ["2.4.4"], confidence=1.0)]
    assert expected_calibration_error(outcomes) > 0.5


def test_erros_de_execucao_sao_reportados() -> None:
    outcomes = [_outcome("a", ["1.1.1"], [], error="boom")]
    metrics = {metric.name: metric for metric in compute_metrics(outcomes)}
    assert metrics["erros_de_execucao"].value == 1.0
