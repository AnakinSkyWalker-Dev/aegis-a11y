"""Contratos de dados do Aegis (Pydantic v2).

Estes modelos sao a fronteira do sistema: o agente, a API, o relatório e o
harness de avaliacao falam todos a mesma lingua. O schema e estrito de proposito
- ele tambem e o schema Structured Output enviado ao LLM.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utcnow() -> datetime:
    """Agora em UTC, com timezone explicito."""
    return datetime.now(UTC)


class ConformanceLevel(StrEnum):
    """Nível de conformidade WCAG."""

    A = "A"
    AA = "AA"
    AAA = "AAA"


class Severity(StrEnum):
    """Severidade de um achado de acessibilidade."""

    BLOCKER = "blocker"
    CRITICAL = "critical"
    SERIOUS = "serious"
    MODERATE = "moderate"
    MINOR = "minor"


class FindingSource(StrEnum):
    """Origem do achado."""

    AXE = "axe"
    """Detectado pelo motor determinístico (axe-core). Confiança alta por construção."""

    AGENT = "agent"
    """Detectado pelo agente LLM, com verificação e evidência."""


class Verdict(StrEnum):
    """Resultado da etapa de verificação cética."""

    CONFIRMED = "confirmed"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"


class AbstentionCode(StrEnum):
    """Sinal de parada estruturado registrado quando o agente não reporta.

    O código torna a abstenção diagnosticável: dá para contar por que o
    agente parou (recuperação, verificação, guardrail, confiança) em vez de
    depender só do texto livre do motivo.
    """

    INVESTIGATION_NOT_VIOLATED = "investigation_not_violated"
    INVESTIGATION_FAILED = "investigation_failed"
    INVESTIGATION_PARSE_FAILED = "investigation_parse_failed"
    VERIFICATION_REFUTED = "verification_refuted"
    VERIFICATION_INCONCLUSIVE = "verification_inconclusive"
    VERIFICATION_UNAVAILABLE = "verification_unavailable"
    GUARDRAIL_EVIDENCE = "guardrail_evidence"
    GUARDRAIL_NORMATIVE = "guardrail_normative"
    LOW_CONFIDENCE = "low_confidence"


class NormativeRef(BaseModel):
    """Referência normativa que fundamenta um achado."""

    model_config = ConfigDict(frozen=True)

    source: str = Field(description="Ex.: 'WCAG 2.2', 'ARIA APG', 'Lei 14.133/2021'")
    sc_id: str | None = Field(default=None, description="Identificador do critério, ex.: '2.4.4'")
    title: str = Field(description="Título do critério ou do artigo")
    level: ConformanceLevel | None = Field(default=None)
    excerpt: str = Field(description="Trecho literal e citável da norma")
    url: str | None = Field(default=None)
    chunk_id: str | None = Field(default=None, description="Chunk do corpus de onde veio")


class Evidence(BaseModel):
    """Evidência verificável que sustenta um achado.

    Regra de ouro do Aegis: um achado sem evidência não existe.
    """

    model_config = ConfigDict(frozen=True)

    source_url: str
    selector: str = Field(description="Seletor CSS do elemento avaliado")
    dom_path: str = Field(description="Caminho hierárquico (body > main > ul > li:nth-child(2))")
    html_excerpt: str = Field(description="Trecho de HTML, truncado")
    text_excerpt: str = Field(description="Texto renderizado relevante")
    attributes: dict[str, str] = Field(default_factory=dict)
    screenshot_path: str | None = Field(default=None, description="Caminho relativo da captura")
    screenshot_box: list[float] | None = Field(
        default=None, description="Caixa [x, y, width, height] em pixels da evidência"
    )
    page_screenshot: str | None = Field(
        default=None, description="Caminho relativo da captura de página inteira"
    )
    axe_rule_id: str | None = Field(
        default=None, description="Regra axe-core equivalente, se houver"
    )


class Finding(BaseModel):
    """Um problema de acessibilidade detectado e verificado."""

    id: str
    sc_id: str = Field(description="Critério de sucesso WCAG, ex.: '2.4.4'")
    sc_title: str
    level: ConformanceLevel
    severity: Severity
    summary: str = Field(description="Título curto do problema, em pt-BR")
    detail: str = Field(description="Explicação de por que falha, em pt-BR")
    impact: str = Field(default="", description="Impacto para a pessoa usuária")
    remediation: str = Field(description="Como corrigir, em linguagem prática")
    code_fix: str | None = Field(default=None, description="Patch HTML/CSS sugerido")
    evidence: list[Evidence] = Field(min_length=1)
    normative_refs: list[NormativeRef] = Field(default_factory=list)
    source: FindingSource
    confidence: float = Field(ge=0.0, le=1.0)
    verified: bool = Field(default=False, description="Passou pela etapa de verificação cética")
    verdict: Verdict | None = Field(default=None)
    legal_note: str | None = Field(
        default=None, description="Enquadramento legal brasileiro aplicável, quando houver"
    )

    @model_validator(mode="after")
    def _check_refs(self) -> Self:
        if not self.normative_refs:
            raise ValueError("um achado precisa referenciar ao menos uma norma")
        return self


class Abstention(BaseModel):
    """Registro de uma recusa deliberada de reportar um achado.

    Abstencao nao e falha: e o mecanismo que mantem a precision honesta. Todo
    abstention vira metrica (taxa de abstention) e pode ser revisada por humano.

    ``kind`` separa as duas coisas que historicamente se confundiam:

    * ``epistemic`` - o agente viu a evidencia e decidiu nao reportar. E uma
      decisao do sistema, e conta para a taxa de abstencao.
    * ``technical`` - o provider falhou (timeout, 429, resposta invalida). Nao
      ha decisao epistemica nenhuma; o caso e um **erro de execucao**, e
      medir a qualidade do agente sobre ele seria medir a rede.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["epistemic", "technical"] = Field(
        default="epistemic",
        description="Abstenção deliberada ou falha técnica do provider",
    )
    code: AbstentionCode | None = Field(
        default=None,
        description="Sinal de parada estruturado (por que o agente não reportou)",
    )
    sc_candidates: list[str] = Field(description="Critérios que o agente considerou")
    reason: str = Field(description="Por que não houve achado reportável")
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_summary: str = Field(default="")


class CoverageReport(BaseModel):
    """Cobertura por critério de sucesso."""

    model_config = ConfigDict(frozen=True)

    criteria_evaluated: list[str] = Field(default_factory=list)
    criteria_detected: dict[str, int] = Field(default_factory=dict)
    criteria_zero_coverage: list[str] = Field(
        default_factory=list,
        description="Critérios sem cobertura automática (gap conhecido do axe-core)",
    )


class AuditStats(BaseModel):
    """Métricas de execução de uma auditoria."""

    model_config = ConfigDict(frozen=True)

    duration_ms: int = 0
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    candidates_triaged: int = 0
    candidates_investigated: int = 0
    findings_reported: int = 0
    abstentions: int = 0
    technical_failures: int = 0
    refutations: int = 0
    axe_violations: int = 0


class AuditReport(BaseModel):
    """Resultado completo de uma auditoria de acessibilidade."""

    id: str
    url: str
    title: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    duration_ms: int = 0
    findings: list[Finding] = Field(default_factory=list)
    abstentions: list[Abstention] = Field(default_factory=list)
    coverage: CoverageReport = Field(default_factory=CoverageReport)
    stats: AuditStats = Field(default_factory=AuditStats)
    normative_chunk_count: int = 0
    schema_version: str = "1.0"

    @property
    def confirmed_findings(self) -> list[Finding]:
        """Achados que passaram pela verificação."""
        return [f for f in self.findings if f.verified]

    @property
    def by_criterion(self) -> dict[str, list[Finding]]:
        """Achados agrupados por critério de sucesso."""
        grouped: dict[str, list[Finding]] = {}
        for finding in self.findings:
            grouped.setdefault(finding.sc_id, []).append(finding)
        return grouped

    @property
    def abstention_counts(self) -> dict[str, int]:
        """Quantidade de abstenções por sinal de parada."""
        counts: dict[str, int] = {}
        for abstention in self.abstentions:
            key = abstention.code.value if abstention.code else "unspecified"
            counts[key] = counts.get(key, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


class PageCapture(StrEnum):
    """Tipos de captura suportados pelo coletor."""

    FULL_PAGE = "full_page"
    VIEWPORT = "viewport"


class NormativeChunk(BaseModel):
    """Unidade indexavel do corpus normativo."""

    model_config = ConfigDict(frozen=True)

    id: str
    source: str
    sc_id: str | None = None
    title: str
    level: ConformanceLevel | None = None
    kind: str = Field(description="normative | intent | test_procedure | legal | technique")
    text: str
    url: str | None = None
    order: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievalHit(BaseModel):
    """Resultado de recuperação no corpus normativo."""

    model_config = ConfigDict(frozen=True)

    chunk: NormativeChunk
    score: float
    bm25_rank: int | None = None
    dense_rank: int | None = None
    rerank_rank: int | None = None
    rerank_score: float | None = None


class EvalCase(BaseModel):
    """Caso do conjunto golden de avaliação."""

    model_config = ConfigDict(frozen=True)

    id: str
    suite: str = "golden"
    kind: str = Field(description="synthetic | real | abstention")
    url: str
    page_html: str | None = Field(default=None, description="HTML local (casos sintéticos)")
    injected: list[str] = Field(default_factory=list, description="Violações injetadas")
    expected_sc_ids: list[str] = Field(default_factory=list)
    expected_axe_rules: list[str] = Field(default_factory=list)
    notes: str = ""


class MetricSummary(BaseModel):
    """Resultado agregado de métricas de avaliação."""

    model_config = ConfigDict(frozen=True)

    name: str
    value: float
    threshold: float | None = None
    passed: bool | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class EvalReport(BaseModel):
    """Relatório de uma execução do harness de avaliação."""

    model_config = ConfigDict(frozen=True)

    suite: str
    ran_at: datetime = Field(default_factory=utcnow)
    model_system: str = ""
    model_judge: str = ""
    n_cases: int = 0
    n_cases_evaluated: int = 0
    metrics: list[MetricSummary] = Field(default_factory=list)
    per_criterion: dict[str, dict[str, float]] = Field(default_factory=dict)
    abstention_codes: dict[str, int] = Field(
        default_factory=dict,
        description="Contagem de abstenções por sinal de parada",
    )
    errors: list[str] = Field(default_factory=list)
    duration_ms: int = 0
    mode: str = Field(default="live", description="live | offline")
    judge_summary: dict[str, Any] = Field(
        default_factory=dict, description="Notas do LLM-as-a-judge (quando roda)"
    )
