"""Metricas do harness de avaliacao.

O Aegis mede o que importa para um auditor de acessibilidade ser confiavel:

* **Precision / Recall / F1** por criterio de sucesso e macro.
* **Taxa de abstention** - quantas vezes o sistema se recusou a reportar.
* **Taxa de alucinacao** - achados cuja evidencia nao existe no HTML real.
* **ECE** (Expected Calibration Error) - confianca declarada x acerto real.
* **Custo por pagina** e **latencia**.

A distincao entre *achado do agente* e *violacao do axe-core* e mantida em
todas as metricas: o baseline deterministico nao pode ser usado para inflar
o resultado do agente.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from aegis.models import AuditReport, EvalCase, MetricSummary


@dataclass(slots=True)
class CaseOutcome:
    """Resultado da auditoria de um caso do conjunto golden."""

    case_id: str
    expected_sc_ids: list[str]
    detected_sc_ids: list[str]
    agent_sc_ids: list[str]
    axe_sc_ids: list[str]
    abstentions: int
    n_findings: int
    hallucinated: int
    cost_usd: float
    duration_ms: int
    llm_calls: int
    notes: str = ""
    error: str = ""
    technical_failures: int = 0
    confidences: list[tuple[float, bool]] = field(default_factory=list)

    @property
    def correct(self) -> bool:
        """Houve ao menos um acerto de criterio?"""
        return bool(set(self.agent_sc_ids) & set(self.expected_sc_ids))

    @property
    def false_positive(self) -> bool:
        """Houve algum criterio reportado que nao era esperado?"""
        extra = set(self.agent_sc_ids) - set(self.expected_sc_ids)
        return bool(extra) and not self.correct

    @property
    def missed(self) -> bool:
        """Houve criterio esperado nao detectado?"""
        return bool(set(self.expected_sc_ids) - set(self.agent_sc_ids))


def _safe_div(numerator: float, denominator: float) -> float:
    """Divisao segura (0 quando o denominador e zero)."""
    return numerator / denominator if denominator else 0.0


# Metricas em que **menor** e melhor: o gate compara com `<=`.
_LOWER_IS_BETTER = frozenset(
    {
        "taxa_de_falso_positivo",
        "taxa_de_alucinacao",
        "ece",
        "falhas_tecnicas",
    }
)


def compute_metrics(
    outcomes: list[CaseOutcome],
    *,
    thresholds: dict[str, float] | None = None,
) -> list[MetricSummary]:
    """Calcula as metricas agregadas do conjunto."""
    thresholds = thresholds or {}
    evaluated = [outcome for outcome in outcomes if not outcome.error]
    metrics: list[MetricSummary] = []

    # --- conjunto de criterios (nivel do criterio) ------------------------
    true_positives = 0
    false_positives = 0
    false_negatives = 0
    for outcome in evaluated:
        expected = set(outcome.expected_sc_ids)
        detected = set(outcome.agent_sc_ids)
        true_positives += len(expected & detected)
        false_positives += len(detected - expected)
        false_negatives += len(expected - detected)

    precision = _safe_div(true_positives, true_positives + false_positives)
    recall = _safe_div(true_positives, true_positives + false_negatives)
    f1 = _safe_div(2 * precision * recall, precision + recall)

    def add(name: str, value: float, detail: dict[str, float] | None = None) -> None:
        threshold = thresholds.get(name)
        if threshold is None:
            passed: bool | None = None
        elif name in _LOWER_IS_BETTER:
            passed = value <= threshold
        else:
            passed = value >= threshold
        metrics.append(
            MetricSummary(
                name=name,
                value=round(value, 6),
                threshold=threshold,
                passed=passed,
                detail=detail or {},
            )
        )

    add(
        "precision_por_criterio",
        precision,
        {
            "tp": float(true_positives),
            "fp": float(false_positives),
            "fn": float(false_negatives),
        },
    )
    add("recall_por_criterio", recall)
    add("f1_por_criterio", f1)

    # --- nivel do caso -----------------------------------------------------
    cases_with_issue = [outcome for outcome in evaluated if outcome.expected_sc_ids]
    clean_cases = [outcome for outcome in evaluated if not outcome.expected_sc_ids]

    case_recall = _safe_div(
        sum(1 for outcome in cases_with_issue if outcome.correct), len(cases_with_issue)
    )
    false_positive_rate = _safe_div(
        sum(1 for outcome in clean_cases if outcome.agent_sc_ids), len(clean_cases)
    )
    add("recall_por_caso", case_recall, {"n": float(len(cases_with_issue))})
    add(
        "taxa_de_falso_positivo",
        false_positive_rate,
        {"n": float(len(clean_cases))},
    )

    # --- comportamento epistemico -----------------------------------------
    total_abstentions = sum(outcome.abstentions for outcome in evaluated)
    total_candidates = sum(outcome.n_findings + outcome.abstentions for outcome in evaluated)
    add(
        "taxa_de_abstencao",
        _safe_div(total_abstentions, total_candidates),
        {"abstencoes": float(total_abstentions), "decisoes": float(total_candidates)},
    )

    # --- falhas tecnicas (nao sao decisoes do agente) -----------------------
    total_technical = sum(outcome.technical_failures for outcome in outcomes)
    add(
        "falhas_tecnicas",
        float(total_technical),
        {"casos": float(len([o for o in outcomes if o.technical_failures]))},
    )

    total_findings = sum(outcome.n_findings for outcome in evaluated)
    total_hallucinated = sum(outcome.hallucinated for outcome in evaluated)
    add(
        "taxa_de_alucinacao",
        _safe_div(total_hallucinated, total_findings),
        {"alucinacoes": float(total_hallucinated), "achados": float(total_findings)},
    )

    # --- calibracao --------------------------------------------------------
    add("ece", expected_calibration_error(evaluated), {"bins": 10})

    # --- custo e latencia --------------------------------------------------
    add(
        "custo_por_pagina_usd",
        _safe_div(sum(outcome.cost_usd for outcome in evaluated), len(evaluated)),
    )
    add(
        "latencia_media_ms",
        _safe_div(sum(outcome.duration_ms for outcome in evaluated), len(evaluated)),
    )
    add(
        "chamadas_llm_por_pagina",
        _safe_div(sum(outcome.llm_calls for outcome in evaluated), len(evaluated)),
    )

    errors = [outcome for outcome in outcomes if outcome.error]
    if errors:
        metrics.append(
            MetricSummary(
                name="erros_de_execucao",
                value=float(len(errors)),
                threshold=thresholds.get("erros_de_execucao"),
                passed=(
                    None
                    if thresholds.get("erros_de_execucao") is None
                    else len(errors) <= thresholds["erros_de_execucao"]
                ),
                detail={"casos": [outcome.case_id for outcome in errors][:20]},
            )
        )

    return metrics


def expected_calibration_error(outcomes: Iterable[CaseOutcome], *, bins: int = 10) -> float:
    """Expected Calibration Error sobre as confiancas declaradas."""
    pairs: list[tuple[float, bool]] = []
    for outcome in outcomes:
        pairs.extend(outcome.confidences)
    if not pairs:
        return 0.0

    total = len(pairs)
    error = 0.0
    for index in range(bins):
        lower = index / bins
        upper = (index + 1) / bins
        bucket = [
            (confidence, correct)
            for confidence, correct in pairs
            if lower <= confidence < upper or (index == bins - 1 and confidence == 1.0)
        ]
        if not bucket:
            continue
        avg_confidence = sum(confidence for confidence, _ in bucket) / len(bucket)
        avg_accuracy = sum(1 for _, correct in bucket if correct) / len(bucket)
        error += (len(bucket) / total) * abs(avg_confidence - avg_accuracy)
    return error


def per_criterion_metrics(outcomes: list[CaseOutcome]) -> dict[str, dict[str, float]]:
    """Metricas por criterio de sucesso (macro)."""
    stats: dict[str, dict[str, float]] = {}
    for outcome in outcomes:
        if outcome.error:
            continue
        expected = set(outcome.expected_sc_ids)
        detected = set(outcome.agent_sc_ids)
        for sc_id in expected | detected:
            bucket = stats.setdefault(sc_id, {"tp": 0.0, "fp": 0.0, "fn": 0.0, "tn": 0.0})
            if sc_id in expected and sc_id in detected:
                bucket["tp"] += 1
            elif sc_id in detected:
                bucket["fp"] += 1
            elif sc_id in expected:
                bucket["fn"] += 1
            else:
                bucket["tn"] += 1

    result: dict[str, dict[str, float]] = {}
    for sc_id, bucket in stats.items():
        precision = _safe_div(bucket["tp"], bucket["tp"] + bucket["fp"])
        recall = _safe_div(bucket["tp"], bucket["tp"] + bucket["fn"])
        f1 = _safe_div(2 * precision * recall, precision + recall)
        result[sc_id] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": bucket["tp"] + bucket["fn"],
        }
    return result


def outcome_from_report(
    case: EvalCase,
    report: AuditReport,
    *,
    page_html: str = "",
) -> CaseOutcome:
    """Compara um relatorio com o ground truth do caso.

    Abstencao epistemica (o agente decidiu nao reportar) conta para a taxa de
    abstencao. Falha tecnica do provider (timeout, 429, resposta invalida)
    **nao**: o caso nao produziu medicao valida, e vira erro de execucao. Sem
    essa separacao, uma cota estourada do provider aparece como se o agente
    tivesse se recusado a reportar - e o recall cai por causa da rede.
    """
    agent_findings = [finding for finding in report.findings if finding.source == "agent"]
    axe_findings = [finding for finding in report.findings if finding.source == "axe"]

    agent_sc_ids = sorted({finding.sc_id for finding in agent_findings})
    axe_sc_ids = sorted({finding.sc_id for finding in axe_findings})

    hallucinated = 0
    confidences: list[tuple[float, bool]] = []
    expected = set(case.expected_sc_ids)

    for finding in agent_findings:
        excerpt = finding.evidence[0].html_excerpt if finding.evidence else ""
        if page_html and excerpt:
            normalized = " ".join(excerpt.split())[:160]
            if normalized and normalized not in " ".join(page_html.split()):
                hallucinated += 1
        correct = finding.sc_id in expected
        confidences.append((finding.confidence, correct))

    epistemic = [item for item in report.abstentions if item.kind == "epistemic"]
    technical = [item for item in report.abstentions if item.kind == "technical"]
    technical_failures = len(technical) or report.stats.technical_failures
    error = ""
    if technical_failures:
        detail = technical[0].reason if technical else "falha técnica registrada"
        error = f"falha técnica do provider ({technical_failures}): {detail}"

    return CaseOutcome(
        case_id=case.id,
        expected_sc_ids=sorted(expected),
        detected_sc_ids=sorted(set(agent_sc_ids) | set(axe_sc_ids)),
        agent_sc_ids=agent_sc_ids,
        axe_sc_ids=axe_sc_ids,
        abstentions=len(epistemic),
        n_findings=len(agent_findings),
        hallucinated=hallucinated,
        cost_usd=report.stats.cost_usd,
        duration_ms=report.stats.duration_ms,
        llm_calls=report.stats.llm_calls,
        notes=case.notes,
        error=error,
        technical_failures=technical_failures,
        confidences=confidences,
    )
