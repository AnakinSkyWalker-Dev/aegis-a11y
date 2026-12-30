"""Schemas de saida do agente (Structured Output).

Cada no do grafo tem seu proprio schema. Isso nao e detalhe: o schema *e* o
contrato de saida, e ele impede que o modelo invente campos (por exemplo, um
``sc_id`` que nao existe na WCAG 2.2 - o guardrail checa isso depois).

Os limites de tamanho (``max_length``) existem por razao **operacional**: eles
viram ``maxLength`` no JSON Schema, e o Ollama (como todo gerador com
grammar) passa a respeitar o limite na geracao. Sem eles, um modelo local
escreve ate o fim do orcamento de tokens - a 1 token/s em CPU, isso e a
diferenca entre 30 segundos e 30 minutos por chamada.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from aegis.llm.schema import TruncatingModel
from aegis.models import ConformanceLevel, Severity, Verdict


class TriageDecision(TruncatingModel):
    """Decisao da triagem: vale investigar este candidato a fundo?"""

    candidate_id: str = Field(max_length=80)
    investigate: bool = Field(description="True se o candidato merece investigação profunda")
    suspected_sc_ids: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Critérios WCAG que o candidato pode violar",
    )
    reason: str = Field(
        default="", max_length=160, description="Justificativa curta para a triagem"
    )
    priority: int = Field(default=5, ge=1, le=10, description="1 = mais urgente")


class TriageBatch(TruncatingModel):
    """Lote de decisoes de triagem."""

    decisions: list[TriageDecision] = Field(default_factory=list)


class InvestigationVerdict(TruncatingModel):
    """Resultado da investigação de um candidato."""

    candidate_id: str = Field(max_length=80)
    violated: bool = Field(description="O critério é de fato violado?")
    sc_id: str = Field(max_length=16, description="Critério de sucesso violado, ex.: '2.4.4'")
    sc_title: str = Field(default="", max_length=120, description="Título do critério")
    level: ConformanceLevel = Field(default=ConformanceLevel.A)
    severity: Severity = Field(default=Severity.MODERATE)
    summary: str = Field(
        max_length=140, description="Título curto do problema, em português do Brasil"
    )
    detail: str = Field(max_length=420, description="Explicação técnica de por que viola, em pt-BR")
    impact: str = Field(
        default="", max_length=320, description="Impacto concreto para a pessoa com deficiência"
    )
    remediation: str = Field(max_length=420, description="Como corrigir, em linguagem prática")
    code_fix: str | None = Field(
        default=None, max_length=700, description="Patch HTML/CSS sugerido"
    )
    confidence: float = Field(ge=0.0, le=1.0, description="Confiança na violação")
    evidence_excerpt: str = Field(
        default="", max_length=420, description="Trecho do HTML que comprova a violação"
    )
    normative_chunk_ids: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Ids dos chunks normativos usados",
    )

    @field_validator("sc_id")
    @classmethod
    def _sc_id_format(cls, value: str) -> str:
        """Garante o formato ``X.Y.Z`` do criterio."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("sc_id vazio")
        return cleaned


class VerificationVerdict(TruncatingModel):
    """Resultado da verificação cética de um achado."""

    candidate_id: str = Field(max_length=80)
    # O veredito e um enum, e nao texto livre: assim o **schema enviado ao
    # provider** carrega o vocabulario valido, o provider fica limitado aos
    # tres vereditos, e a validacao local nao depende de um validador extra.
    verdict: Verdict = Field(description="confirmed | refuted | inconclusive")
    confidence: float = Field(ge=0.0, le=1.0)
    # 600 e o limite: uma justificativa de 400 caracteres e curta demais para
    # "por que o achado se sustenta ou nao" - o gpt-oss a estourou e o
    # provider recusou a geracao (HTTP 400). Acima do limite o texto e
    # truncado, nao reprovado (ver ``TruncatingModel``).
    reasoning: str = Field(max_length=600, description="Por que o achado se sustenta ou não")
    problems: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Problemas encontrados na detecção original (ex.: evidência fraca)",
    )
    corrected_sc_id: str | None = Field(
        default=None, max_length=16, description="Critério correto, se o original estava errado"
    )

    @field_validator("verdict", mode="before")
    @classmethod
    def _normalize_verdict(cls, value: Any) -> Any:
        """Aceita o veredito em qualquer caixa (o enum e case-sensitive)."""
        if isinstance(value, str):
            return value.strip().lower()
        return value


class LegalFraming(BaseModel):
    """Enquadramento legal brasileiro aplicável ao achado."""

    applicable: bool = Field(description="Há enquadramento legal relevante?")
    sources: list[str] = Field(default_factory=list, description="Referências legais citadas")
    note: str = Field(default="", description="Explicação curta do enquadramento")
