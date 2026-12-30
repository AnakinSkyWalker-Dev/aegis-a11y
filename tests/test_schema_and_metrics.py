"""Testes do schema estrito e das metricas do harness.

Duas armadilhas reais ja encontradas aqui:

1. O ``required`` original do Pydantic omite campos com valor padrao, mas o
   modo estrito (OpenAI ``strict``, Groq) exige **todos** os campos. Sem a
   normalizacao, o provedor responde 400.
2. Metricas em que "menor e melhor" (falso positivo, alucinacao, ECE) eram
   comparadas com ``>=`` - o gate reprovava o sistema mesmo com zero de falso
   positivo.
"""

from __future__ import annotations

import json
from typing import Any

from evals.metrics import CaseOutcome, compute_metrics

from aegis.llm.schema import to_strict_schema


def test_schema_estrito_exige_todos_os_campos() -> None:
    """Todo campo, ate o que tem default, precisa estar em 'required'."""
    from evals.judge import JudgeBatch

    schema = to_strict_schema(JudgeBatch)
    definitions = schema.get("$defs", {})
    assert definitions, "o schema precisa expor as definicoes aninhadas"
    for name, definition in definitions.items():
        properties = set(definition.get("properties", {}))
        required = set(definition.get("required", []))
        assert properties == required, f"'{name}': {properties - required} fora do required"


def test_schema_estrito_tem_uma_so_camada_de_definicoes() -> None:
    """Nenhum 'required' antigo sobrevive dentro de '$defs'."""
    from aegis.agent.schemas import InvestigationVerdict

    schema = to_strict_schema(InvestigationVerdict)
    serialized = json.dumps(schema)
    assert '"default"' not in serialized
    assert '"title"' not in serialized


def _outcomes(**kwargs: Any) -> list[CaseOutcome]:
    """Constroi um caso sintetico para o harness."""
    defaults: dict[str, Any] = {
        "case_id": "c1",
        "expected_sc_ids": ["1.1.1"],
        "detected_sc_ids": ["1.1.1"],
        "agent_sc_ids": ["1.1.1"],
        "axe_sc_ids": [],
        "abstentions": 0,
        "n_findings": 1,
        "hallucinated": 0,
        "cost_usd": 0.0,
        "duration_ms": 1000,
        "llm_calls": 2,
    }
    defaults.update(kwargs)
    return [CaseOutcome(**defaults)]


def test_metrica_de_falso_positivo_usa_limiar_invertido() -> None:
    """Zero de falso positivo tem de PASSAR em um limiar de 0,15."""
    metrics = compute_metrics(
        _outcomes(expected_sc_ids=[], detected_sc_ids=[], agent_sc_ids=[], n_findings=0),
        thresholds={"taxa_de_falso_positivo": 0.15},
    )
    metric = next(m for m in metrics if m.name == "taxa_de_falso_positivo")
    assert metric.value == 0.0
    assert metric.passed is True


def test_metrica_de_alucinacao_usa_limiar_invertido() -> None:
    """Mesma regra para a taxa de alucinacao."""
    metrics = compute_metrics(
        _outcomes(hallucinated=0, n_findings=3),
        thresholds={"taxa_de_alucinacao": 0.05},
    )
    metric = next(m for m in metrics if m.name == "taxa_de_alucinacao")
    assert metric.passed is True

    metrics_bad = compute_metrics(
        _outcomes(hallucinated=3, n_findings=3),
        thresholds={"taxa_de_alucinacao": 0.05},
    )
    metric_bad = next(m for m in metrics_bad if m.name == "taxa_de_alucinacao")
    assert metric_bad.passed is False


def test_metrica_de_qualidade_usa_limiar_normal() -> None:
    """Precision alta passa; precision baixa reprova."""
    metrics = compute_metrics(_outcomes(), thresholds={"precision_por_criterio": 0.80})
    metric = next(m for m in metrics if m.name == "precision_por_criterio")
    assert metric.value == 1.0
    assert metric.passed is True

    metrics_bad = compute_metrics(
        _outcomes(agent_sc_ids=["2.4.4"], detected_sc_ids=["2.4.4"]),
        thresholds={"precision_por_criterio": 0.80},
    )
    metric_bad = next(m for m in metrics_bad if m.name == "precision_por_criterio")
    assert metric_bad.passed is False
