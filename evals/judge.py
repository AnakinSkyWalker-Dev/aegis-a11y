"""LLM-as-a-judge para a qualidade textual dos achados.

As metricas deterministicas (precision/recall) medem *se* o achado e
correto. Esta camada mede *a qualidade da entrega*: o texto explica o
problema de forma util para quem vai corrigir?

O judge roda em um fornecedor **diferente** do sistema sob teste (por padrao
Anthropic), porque a literatura recomenda isso para reduzir o vies de familia
do LLM-as-a-judge.

Limite declarado: este judge **nao foi validado de forma independente**. O
README reporta as notas como indicativas, nao como metricas de referencia.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import Field

from aegis.llm.client import LLMClient, complete_with_relaxed_fallback
from aegis.llm.schema import TruncatingModel
from aegis.logging import get_logger
from aegis.models import Finding

log = get_logger(__name__)

JUDGE_SYSTEM = """
Voce e um avaliador de qualidade de relatorios de acessibilidade web.
Avalie cada achado em 4 dimensoes, de 1 a 5:

- `precisao`: a descricao do problema esta tecnicamente correta para o criterio WCAG citado?
- `acao`: a correcao sugerida e concreta e aplicavel sem knowledge extra?
- `fundamentacao`: o achado se apoia na evidencia fornecida (HTML, seletor, norma)?
- `clareza`: o texto esta em portugues do Brasil, claro e sem jargao inutil?

Escala: 1 = muito ruim, 3 = aceitavel, 5 = excelente.
Nao invente problemas: se o achado estiver correto e claro, de as notas maximas.
""".strip()


class JudgeScore(TruncatingModel):
    """Notas de um achado."""

    finding_id: str
    precisao: int = Field(ge=1, le=5)
    acao: int = Field(ge=1, le=5)
    fundamentacao: int = Field(ge=1, le=5)
    clareza: int = Field(ge=1, le=5)
    comentario: str = Field(default="", max_length=240)


class JudgeBatch(TruncatingModel):
    """Lote de notas."""

    notas: list[JudgeScore] = Field(default_factory=list)


@dataclass(slots=True)
class JudgeSummary:
    """Resumo das notas do judge."""

    n_findings: int
    means: dict[str, float]
    by_finding: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        """Serializa o resumo."""
        return {
            "n_findings": self.n_findings,
            "means": self.means,
            "by_finding": self.by_finding,
        }


def _finding_payload(finding: Finding) -> str:
    """Serializa um achado para o judge."""
    evidence = finding.evidence[0] if finding.evidence else None
    refs = "\n".join(
        f"- {ref.source} SC {ref.sc_id or '-'}: {ref.excerpt[:200]}"
        for ref in finding.normative_refs
    )
    return json.dumps(
        {
            "id": finding.id,
            "criterio": f"{finding.sc_id} ({finding.level})",
            "resumo": finding.summary,
            "detalhe": finding.detail,
            "impacto": finding.impact,
            "correcao": finding.remediation,
            "patch": finding.code_fix,
            "seletor": evidence.selector if evidence else "",
            "html": (evidence.html_excerpt[:600] if evidence else ""),
            "norma": refs,
        },
        ensure_ascii=False,
        indent=2,
    )


def judge_findings(
    findings: list[Finding],
    *,
    client: LLMClient,
    model: str,
    batch_size: int = 6,
    max_tokens: int = 1600,
) -> JudgeSummary:
    """Avalia a qualidade textual de uma lista de achados.

    ``max_tokens`` e ``batch_size`` sao ajustaveis porque alguns providers
    impõem teto de tokens de saida por requisicao: pedir mais do que o teto
    e rejeitado com 429 antes de qualquer token sair.
    """
    if not findings:
        return JudgeSummary(n_findings=0, means={}, by_finding=[])

    scores: list[JudgeScore] = []
    for start in range(0, len(findings), batch_size):
        batch = findings[start : start + batch_size]
        payload = "\n\n".join(_finding_payload(finding) for finding in batch)
        prompt = (
            "Avalie os achados abaixo conforme a rubrica. Preserve o id de cada "
            "achado exatamente como veio.\n\n" + payload
        )
        try:
            response = complete_with_relaxed_fallback(
                client,
                system=JUDGE_SYSTEM,
                prompt=prompt,
                model=model,
                max_tokens=max_tokens,
                schema_model=JudgeBatch,
                json_name="judge_batch",
            )
            parsed = JudgeBatch.model_validate(response.json())
            scores.extend(parsed.notas)
        except Exception as exc:
            log.warning("judge.failed", error=str(exc))

    if not scores:
        return JudgeSummary(n_findings=len(findings), means={}, by_finding=[])

    means = {
        dimension: round(sum(getattr(score, dimension) for score in scores) / len(scores), 3)
        for dimension in ("precisao", "acao", "fundamentacao", "clareza")
    }
    return JudgeSummary(
        n_findings=len(findings),
        means=means,
        by_finding=[score.model_dump() for score in scores],
    )


def save_summary(summary: JudgeSummary, path: Path) -> Path:
    """Salva o resumo do judge em JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path
