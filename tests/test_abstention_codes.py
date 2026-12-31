"""Testes dos sinais de parada estruturados da abstencao."""

from __future__ import annotations

import json

from aegis.agent.candidates import Candidate
from aegis.agent.guardrails import build_abstention
from aegis.models import Abstention, AbstentionCode, AuditReport


def _candidate() -> Candidate:
    return Candidate(
        id="cand_1",
        element_index=0,
        selector="html > body > a",
        kind="link_generic_purpose",
        suspected_sc_ids=["2.4.4"],
        signal="Link com texto nao descritivo",
        html="<a href='/x'>clique aqui</a>",
        text="clique aqui",
    )


def test_build_abstention_preserva_codigo_de_parada() -> None:
    item = build_abstention(
        _candidate(),
        reason="Verificação refutou o achado.",
        confidence=0.9,
        code=AbstentionCode.VERIFICATION_REFUTED,
    )
    assert item.code is AbstentionCode.VERIFICATION_REFUTED
    payload = json.loads(item.model_dump_json())
    assert payload["code"] == "verification_refuted"


def test_abstention_sem_codigo_continua_valida() -> None:
    """Relatorios antigos (sem o campo code) validam sem erro."""
    item = Abstention(
        sc_candidates=["2.4.4"],
        reason="motivo antigo",
        confidence=0.5,
    )
    assert item.code is None


def test_audit_report_conta_abstenciones_por_sinal() -> None:
    report = AuditReport(
        id="audit_1",
        url="https://exemplo.com/",
        abstentions=[
            Abstention(
                sc_candidates=["2.4.4"],
                reason="a",
                confidence=0.9,
                code=AbstentionCode.VERIFICATION_REFUTED,
            ),
            Abstention(
                sc_candidates=["1.1.1"],
                reason="b",
                confidence=0.9,
                code=AbstentionCode.VERIFICATION_REFUTED,
            ),
            Abstention(
                sc_candidates=["2.4.6"],
                reason="c",
                confidence=0.4,
                code=AbstentionCode.LOW_CONFIDENCE,
            ),
        ],
    )
    assert report.abstention_counts == {
        "verification_refuted": 2,
        "low_confidence": 1,
    }
