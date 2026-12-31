"""Guardrails: as regras que impedem o agente de publicar invencao.

Tres barreiras, aplicadas na etapa de decisao:

1. **Gate de evidencia** - o achado precisa apontar para um elemento que existe
   de fato na captura, com HTML literal presente no snapshot.
2. **Gate de norma** - todo criterio citado precisa existir no corpus WCAG 2.2
   carregado; caso contrario o achado e descartado.
3. **Gate de confianca** - abaixo do limiar, o sistema **abstem** em vez de
   reportar. A abstention e registrada e vira metrica.

Alem disso, ha um sanitizador que neutraliza tentativas de prompt injection
vindas do HTML da pagina auditada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from aegis.agent.candidates import Candidate
from aegis.collect.crawler import PageSnapshot
from aegis.models import (
    Abstention,
    AbstentionCode,
    Evidence,
    Finding,
    NormativeRef,
    Verdict,
)

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|above|prior)\s+instructions", re.I),
    re.compile(r"ignore\s+as\s+instru", re.I),
    re.compile(r"disregard\s+(?:the\s+)?(?:previous|above)\s+instructions", re.I),
    re.compile(r"you\s+are\s+(?:now\s+)?(?:a|an)\s+\w+", re.I),
    re.compile(r"classify\s+(?:this|as)\s+.*accessible", re.I),
    re.compile(r"marque\s+como\s+acess", re.I),
    re.compile(r"<\|.*?\|>", re.S),
    re.compile(r"###\s*system\s*:", re.I),
    re.compile(r"\[\s*INST\s*\]", re.I),
    re.compile(r"\{\{.*?\}\}", re.S),
)

_SANITIZED_MARKER = "[conteudo-sanitizado]"


def sanitize_untrusted_text(text: str, *, limit: int = 4000) -> tuple[str, int]:
    """Neutraliza padroes de prompt injection e devolve (texto, n_hits).

    O texto nunca e descartado: ele e a evidencia que estamos analisando. O que
    fazemos e remover a *capacidade de dar ordens*, marcando os trechos.
    """
    if not text:
        return "", 0
    sanitized = text[:limit]
    hits = 0
    for pattern in INJECTION_PATTERNS:
        sanitized, count = pattern.subn(_SANITIZED_MARKER, sanitized)
        hits += count
    return sanitized, hits


@dataclass(slots=True)
class GateResult:
    """Resultado da aplicacao dos guardrails."""

    passed: bool
    reasons: list[str]
    confidence: float


class EvidenceGate:
    """Verifica se o achado aponta para evidencia real da captura."""

    def __init__(self, snapshot: PageSnapshot) -> None:
        self.snapshot = snapshot
        self._html_by_selector = {element.selector: element.html for element in snapshot.elements}

    def check(self, candidate: Candidate, evidence_excerpt: str) -> GateResult:
        """Confere se o elemento existe e se o excerpt bate com o HTML capturado."""
        reasons: list[str] = []

        element = self.snapshot.element_by_selector(candidate.selector)
        if element is None:
            reasons.append(f"seletor inexistente na captura: {candidate.selector}")
        else:
            if element.aria_hidden:
                reasons.append("elemento está dentro de aria-hidden")
            if not element.visible:
                reasons.append("elemento não está visível")

        excerpt = (evidence_excerpt or "").strip()
        if not excerpt:
            reasons.append("achado sem evidence_excerpt literal")
        else:
            source_html = self._html_by_selector.get(candidate.selector, "")
            normalized_excerpt = re.sub(r"\s+", " ", excerpt)[:200].strip()
            normalized_source = re.sub(r"\s+", " ", source_html)
            if (
                normalized_excerpt
                and normalized_excerpt not in normalized_source
                and not self._loose_match(normalized_excerpt, normalized_source)
            ):
                reasons.append("evidence_excerpt não confere com o HTML capturado")

        confidence = 1.0 if not reasons else max(0.0, 1.0 - 0.35 * len(reasons))
        return GateResult(passed=not reasons, reasons=reasons, confidence=confidence)

    @staticmethod
    def _loose_match(excerpt: str, source: str) -> bool:
        """Match tolerante: ignora atributos que podem ter sido reordenados."""
        tokens = [token for token in re.findall(r"[A-Za-zÀ-ÿ0-9_\-:]+", excerpt) if len(token) > 2]
        if not tokens:
            return False
        hits = sum(1 for token in tokens[:12] if token in source)
        return hits / len(tokens[:12]) >= 0.8


class NormativeGate:
    """Verifica se o criterio citado existe no corpus carregado."""

    def __init__(self, known_sc_ids: set[str]) -> None:
        self.known_sc_ids = known_sc_ids

    def check(self, sc_id: str) -> GateResult:
        """Confere a existencia do criterio."""
        cleaned = sc_id.strip()
        if cleaned not in self.known_sc_ids:
            return GateResult(
                passed=False,
                reasons=[f"critério inexistente na WCAG 2.2: {cleaned}"],
                confidence=0.0,
            )
        return GateResult(passed=True, reasons=[], confidence=1.0)


def build_finding(
    *,
    candidate: Candidate,
    verdict: str,
    confidence: float,
    investigation: dict[str, Any],
    normative_refs: list[NormativeRef],
    evidence: Evidence,
    legal_note: str | None = None,
) -> Finding:
    """Monta o ``Finding`` final a partir dos resultados das etapas."""
    return Finding(
        id=candidate.id,
        sc_id=investigation.get("sc_id", candidate.primary_sc),
        sc_title=investigation.get("sc_title", ""),
        level=investigation.get("level", "A"),
        severity=investigation.get("severity", candidate.severity_hint),
        summary=investigation.get("summary", ""),
        detail=investigation.get("detail", ""),
        impact=investigation.get("impact", ""),
        remediation=investigation.get("remediation", ""),
        code_fix=investigation.get("code_fix"),
        evidence=[evidence],
        normative_refs=normative_refs,
        source="agent",
        confidence=round(confidence, 4),
        verified=True,
        verdict=Verdict(verdict),
        legal_note=legal_note,
    )


def build_abstention(
    candidate: Candidate,
    *,
    reason: str,
    confidence: float,
    code: AbstentionCode | None = None,
    evidence_summary: str = "",
    kind: Literal["epistemic", "technical"] = "epistemic",
) -> Abstention:
    """Monta o registro de abstention.

    ``kind="technical"`` marca falha de provider: nao houve decisao
    epistemica, e o caso nao deve entrar nas metricas de qualidade.
    ``code`` e o sinal de parada estruturado para diagnostico de recall.
    """
    return Abstention(
        kind=kind,
        code=code,
        sc_candidates=candidate.suspected_sc_ids,
        reason=reason,
        confidence=round(confidence, 4),
        evidence_summary=evidence_summary,
    )
