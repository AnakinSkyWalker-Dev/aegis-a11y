"""Nos do agente de auditoria.

Cada no e uma etapa com um objetivo unico e um custo proprio:

===============  ==========================================  ==================
No               Objetivo                                   Modelo
===============  ==========================================  ==================
``triage``       descartar o que nao vale investigar          barato
``investigate``  julgar o candidato contra a norma           multimodal forte
``verify``       tentar refutar o achado                     multimodal forte
``decide``       aplicar guardrails e emitir/abstentir      (deterministico)
===============  ==========================================  ==================

O no ``decide`` nao chama LLM: e a unica barreira deterministica entre a
opiniao do modelo e o que sai no relatorio.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from aegis.agent.candidates import Candidate, generate_candidates
from aegis.agent.guardrails import (
    EvidenceGate,
    NormativeGate,
    build_abstention,
    build_finding,
    sanitize_untrusted_text,
)
from aegis.agent.prompts import (
    INVESTIGATE_SYSTEM,
    TRIAGE_SYSTEM,
    VERIFY_SYSTEM,
    investigate_prompt,
    triage_prompt,
    verify_prompt,
)
from aegis.agent.schemas import (
    InvestigationVerdict,
    TriageDecision,
    VerificationVerdict,
)
from aegis.collect.crawler import PageSnapshot
from aegis.collect.imaging import crop_region, read_image_bytes
from aegis.config import Settings
from aegis.llm.client import LLMClient
from aegis.llm.schema import to_strict_schema
from aegis.logging import get_logger
from aegis.models import (
    AuditReport,
    AuditStats,
    CoverageReport,
    Evidence,
    Finding,
    FindingSource,
    NormativeRef,
    Severity,
    Verdict,
)
from aegis.rag.index import HybridRetriever
from aegis.utils import stable_id, truncate

log = get_logger(__name__)

TRIAGE_BATCH_SIZE = 8


class TriageBatch(BaseModel):
    """Lote de decisoes de triagem."""

    decisions: list[TriageDecision] = Field(default_factory=list)


@dataclass(slots=True)
class AgentStats:
    """Acumulador de metricas da execucao."""

    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    candidates_triaged: int = 0
    candidates_investigated: int = 0
    findings_reported: int = 0
    abstentions: int = 0
    refutations: int = 0
    axe_violations: int = 0
    injection_attempts: int = 0

    def absorb(self, response: Any) -> None:
        """Acumula o custo de uma resposta de LLM."""
        self.llm_calls += 1
        self.tokens_in += response.usage_in
        self.tokens_out += response.usage_out
        self.cost_usd += response.cost_usd


@dataclass(slots=True)
class AuditState:
    """Estado compartilhado entre os nos do grafo."""

    snapshot: PageSnapshot
    candidates: list[Candidate] = field(default_factory=list)
    selected: list[Candidate] = field(default_factory=list)
    investigations: list[dict[str, Any]] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    abstentions: list[Any] = field(default_factory=list)
    stats: AgentStats = field(default_factory=AgentStats)
    trace: list[str] = field(default_factory=list)
    legal_notes: dict[str, str] = field(default_factory=dict)
    started_at: float = field(default_factory=time.perf_counter)

    def note(self, step: str) -> None:
        """Registra um passo no rastro de execucao."""
        self.trace.append(step)
        log.info("agent.step", step=step)


class AuditAgent:
    """Implementa os nos do agente."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        retriever: HybridRetriever,
        settings: Settings,
    ) -> None:
        self.llm = llm
        self.retriever = retriever
        self.settings = settings
        self._known_sc_ids = {chunk.sc_id for chunk in retriever.chunks if chunk.sc_id}

    # ------------------------------------------------------------- TRIAGEM
    def triage(self, state: AuditState) -> AuditState:
        """Descarta candidatos que nao merecem investigacao profunda."""
        candidates = generate_candidates(state.snapshot)
        state.candidates = candidates
        state.stats.candidates_triaged = len(candidates)
        state.note(f"triage: {len(candidates)} candidatos deterministicos")

        if not candidates:
            return state

        selected: list[Candidate] = []
        for start in range(0, len(candidates), TRIAGE_BATCH_SIZE):
            batch = candidates[start : start + TRIAGE_BATCH_SIZE]
            decisions = self._triage_batch(batch, state)
            by_id = {decision.candidate_id: decision for decision in decisions}
            for candidate in batch:
                decision = by_id.get(candidate.id)
                if decision is None:
                    # Sem decisao do modelo: mantem o candidato (o gate final decide).
                    selected.append(candidate)
                    continue
                if decision.investigate:
                    if decision.suspected_sc_ids:
                        candidate = candidate.model_copy(
                            update={"suspected_sc_ids": decision.suspected_sc_ids}
                        )
                    selected.append(candidate)

        state.selected = selected[: self.settings.max_candidates]
        state.note(f"triage: {len(state.selected)} selecionados para investigacao")
        return state

    def _triage_batch(self, batch: list[Candidate], state: AuditState) -> list[TriageDecision]:
        """Classifica um lote de candidatos."""
        prompt = triage_prompt(batch)
        try:
            response = self.llm.complete(
                system=TRIAGE_SYSTEM,
                prompt=prompt,
                model=self.settings.model_for("triage"),
                temperature=0.0,
                max_tokens=1200,
                json_schema=to_strict_schema(TriageBatch, bounded=self.settings.llm_bounded_output),
                json_name="triage_batch",
            )
        except Exception as exc:
            log.warning("triage.failed", error=str(exc))
            return []
        state.stats.absorb(response)
        try:
            payload = TriageBatch.model_validate(response.json())
        except Exception as exc:
            log.warning("triage.parse_failed", error=str(exc))
            return []
        return payload.decisions

    # --------------------------------------------------------- INVESTIGACAO
    def investigate(self, state: AuditState) -> AuditState:
        """Julga cada candidato selecionado contra a norma."""
        if not state.selected:
            state.note("investigate: nada a investigar")
            return state

        for candidate in state.selected:
            hits = self._retrieve_for(candidate)
            evidence = self._build_evidence(state.snapshot, candidate, state)
            model = self.settings.model_for("investigate")
            multimodal = self._vision_enabled(model)
            images = self._images_for(state.snapshot, candidate) if multimodal else []

            prompt = investigate_prompt(
                candidate,
                hits,
                page_context=self._page_context(state.snapshot),
                multimodal=multimodal,
            )
            try:
                response = self.llm.complete(
                    system=INVESTIGATE_SYSTEM,
                    prompt=prompt,
                    model=model,
                    images=images,
                    temperature=0.0,
                    max_tokens=2000,
                    json_schema=to_strict_schema(
                        InvestigationVerdict, bounded=self.settings.llm_bounded_output
                    ),
                    json_name="investigation",
                )
            except Exception as exc:
                log.warning("investigate.failed", candidate=candidate.id, error=str(exc))
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason=f"Falha tecnica na investigacao: {exc}",
                        confidence=0.0,
                    )
                )
                continue

            self._absorb(state, response)
            state.stats.candidates_investigated += 1
            try:
                verdict = InvestigationVerdict.model_validate(response.json())
            except Exception as exc:
                log.warning("investigate.parse_failed", candidate=candidate.id, error=str(exc))
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason="Resposta do modelo nao seguem o schema esperado.",
                        confidence=0.0,
                    )
                )
                continue

            state.investigations.append(
                {
                    "candidate": candidate,
                    "verdict": verdict,
                    "hits": hits,
                    "evidence": evidence,
                    "normative_refs": [self._to_ref(hit) for hit in hits[:3]],
                }
            )

        state.note(f"investigate: {len(state.investigations)} avaliados")
        return state

    # ---------------------------------------------------------- VERIFICACAO
    def verify(self, state: AuditState) -> AuditState:
        """Verificacao cetica dos achados propostos."""
        proposed = [item for item in state.investigations if item["verdict"].violated]
        if not proposed:
            state.note("verify: nenhum achado proposto")
            return state

        for item in proposed:
            candidate: Candidate = item["candidate"]
            verdict: InvestigationVerdict = item["verdict"]
            hits = item["hits"]
            model = self.settings.model_for("verify")
            multimodal = self._vision_enabled(model)
            images = self._images_for(state.snapshot, candidate) if multimodal else []

            summary = (
                f"criterio={verdict.sc_id} ({verdict.sc_title})\n"
                f"resumo={verdict.summary}\n"
                f"detalhe={verdict.detail}\n"
                f"evidencia={verdict.evidence_excerpt}"
            )
            try:
                response = self.llm.complete(
                    system=VERIFY_SYSTEM,
                    prompt=verify_prompt(candidate, summary, hits, multimodal=multimodal),
                    model=model,
                    images=images,
                    temperature=0.0,
                    max_tokens=1400,
                    json_schema=to_strict_schema(
                        VerificationVerdict, bounded=self.settings.llm_bounded_output
                    ),
                    json_name="verification",
                )
            except Exception as exc:
                log.warning("verify.failed", candidate=candidate.id, error=str(exc))
                item["verification"] = None
                continue

            self._absorb(state, response)
            try:
                item["verification"] = VerificationVerdict.model_validate(response.json())
            except Exception as exc:
                log.warning("verify.parse_failed", candidate=candidate.id, error=str(exc))
                item["verification"] = None

        state.note(f"verify: {len(proposed)} achados verificados")
        return state

    # -------------------------------------------------------------- DECISAO
    def decide(self, state: AuditState) -> AuditState:
        """Aplica os guardrails e emite achados ou abstentions."""
        evidence_gate = EvidenceGate(state.snapshot)
        normative_gate = NormativeGate(self._known_sc_ids)

        for item in state.investigations:
            candidate: Candidate = item["candidate"]
            verdict: InvestigationVerdict = item["verdict"]

            if not verdict.violated:
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason="Investigacao concluiu que o criterio nao e violado.",
                        confidence=verdict.confidence,
                        evidence_summary=truncate(verdict.evidence_excerpt, 240),
                    )
                )
                state.stats.abstentions += 1
                continue

            verification: VerificationVerdict | None = item.get("verification")
            if verification is None:
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason="Verificacao nao pode ser concluida - abstido por seguranca.",
                        confidence=verdict.confidence,
                    )
                )
                state.stats.abstentions += 1
                continue

            if verification.verdict == "refuted":
                state.stats.refutations += 1
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason=f"Verificacao refutou o achado: {verification.reasoning}",
                        confidence=verification.confidence,
                    )
                )
                state.stats.abstentions += 1
                continue

            if verification.verdict == "inconclusive":
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason=f"Verificacao inconclusiva: {verification.reasoning}",
                        confidence=verification.confidence,
                    )
                )
                state.stats.abstentions += 1
                continue

            # --- guardrails deterministicos --------------------------------
            gate = evidence_gate.check(candidate, verdict.evidence_excerpt)
            sc_id = verification.corrected_sc_id or verdict.sc_id
            normative = normative_gate.check(sc_id)
            confidence = min(verdict.confidence, verification.confidence) * gate.confidence

            problems = [*gate.reasons, *normative.reasons]
            if problems:
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason="Guardrail bloqueou o achado: " + "; ".join(problems),
                        confidence=confidence,
                    )
                )
                state.stats.abstentions += 1
                continue

            if confidence < self.settings.confidence_min:
                state.abstentions.append(
                    build_abstention(
                        candidate,
                        reason=(
                            f"Confianca {confidence:.2f} abaixo do limiar "
                            f"{self.settings.confidence_min:.2f} - abstido."
                        ),
                        confidence=confidence,
                    )
                )
                state.stats.abstentions += 1
                continue

            finding = build_finding(
                candidate=candidate,
                verdict=verification.verdict,
                confidence=confidence,
                investigation=verdict.model_dump(),
                normative_refs=item["normative_refs"],
                evidence=item["evidence"],
                legal_note=state.legal_notes.get(candidate.id),
            )
            state.findings.append(finding)
            state.stats.findings_reported += 1

        state.note(f"decide: {len(state.findings)} achados, {len(state.abstentions)} abstencoes")
        return state

    # ------------------------------------------------------------- AUXILIAR
    def _absorb(self, state: AuditState, response: Any) -> None:
        """Acumula custo de uma resposta no estado da execucao."""
        state.stats.absorb(response)

    def _retrieve_for(self, candidate: Candidate) -> list[Any]:
        """Recupera trechos normativos para o candidato."""
        query_parts = [
            candidate.signal,
            candidate.text[:200],
            candidate.accessible_name[:120],
            " ".join(candidate.suspected_sc_ids),
        ]
        query = " ".join(part for part in query_parts if part)
        try:
            return self.retriever.search(query, top_k=self.settings.reranker_top_k + 2)
        except Exception as exc:  # pragma: no cover - falha de indice
            log.warning("retriever.failed", error=str(exc))
            return []

    def _build_evidence(
        self, snapshot: PageSnapshot, candidate: Candidate, state: AuditState
    ) -> Evidence:
        """Monta a evidencia verificavel do candidato."""
        element = snapshot.element_by_selector(candidate.selector)
        html = element.html if element else candidate.html
        sanitized, injections = sanitize_untrusted_text(
            html, limit=self.settings.max_evidence_chars
        )
        state.stats.injection_attempts += injections
        return Evidence(
            source_url=snapshot.url,
            selector=candidate.selector,
            dom_path=candidate.selector,
            html_excerpt=sanitized,
            text_excerpt=truncate(candidate.text, 400),
            attributes=candidate.attributes,
            screenshot_path=(
                snapshot.screenshots.get("full_page") if snapshot.screenshots else None
            ),
            page_screenshot=(
                snapshot.screenshots.get("viewport") if snapshot.screenshots else None
            ),
            screenshot_box=candidate.box,
            axe_rule_id=None,
        )

    def _vision_enabled(self, model: str) -> bool:
        """Informa se o modelo do no aceita imagens.

        No modo local padrao os modelos instalados sao de texto: em vez de
        anexar imagem (que causaria erro 400) o agente degrada o prompt e
        informa ao modelo que so ha texto.
        """
        try:
            return bool(self.llm.supports_vision(model))
        except Exception as exc:  # pragma: no cover - cliente sem deteccao
            log.warning("agent.vision_probe_failed", model=model, error=str(exc))
            return False

    def _images_for(self, snapshot: PageSnapshot, candidate: Candidate) -> list[bytes]:
        """Prepara as imagens enviadas ao modelo multimodal."""
        images: list[bytes] = []
        full_page = snapshot.screenshots.get("full_page")
        if full_page and candidate.box:
            crop = crop_region(full_page, candidate.box)
            if crop:
                images.append(crop)
        viewport = snapshot.screenshots.get("viewport")
        if viewport:
            data = read_image_bytes(viewport)
            if data:
                images.append(data)
        return images[:2]

    @staticmethod
    def _page_context(snapshot: PageSnapshot) -> str:
        """Resumo textual da pagina, para contexto."""
        parts = [f"title={snapshot.title}", f"lang={snapshot.lang or '(sem lang)'}"]
        headings = [
            element.text.strip()[:80] for element in snapshot.headings[:12] if element.text.strip()
        ]
        if headings:
            parts.append("headings=" + " / ".join(headings))
        return " | ".join(parts)

    @staticmethod
    def _to_ref(hit: Any) -> NormativeRef:
        """Converte um hit de recuperacao em referencia normativa."""
        chunk = hit.chunk
        return NormativeRef(
            source=chunk.source,
            sc_id=chunk.sc_id,
            title=chunk.title,
            level=chunk.level,
            excerpt=truncate(chunk.text, 700),
            url=chunk.url,
            chunk_id=chunk.id,
        )

    # ------------------------------------------------------------ RELATORIO
    def build_report(self, state: AuditState, *, report_id: str | None = None) -> AuditReport:
        """Monta o relatorio final a partir do estado."""
        stats = state.stats
        # perf_counter() mede tempo desde o inicio do processo: a duracao da
        # auditoria e a diferenca entre o inicio da execucao e agora.
        duration = int((time.perf_counter() - state.started_at) * 1000)
        findings = list(state.findings)

        by_criterion: dict[str, int] = {}
        for finding in findings:
            by_criterion[finding.sc_id] = by_criterion.get(finding.sc_id, 0) + 1

        return AuditReport(
            id=report_id or stable_id("audit", state.snapshot.url, str(duration)),
            url=state.snapshot.url,
            title=state.snapshot.title,
            findings=findings,
            abstentions=list(state.abstentions),
            coverage=CoverageReport(
                criteria_evaluated=sorted({c.primary_sc for c in state.candidates if c.primary_sc}),
                criteria_detected=by_criterion,
                criteria_zero_coverage=sorted(
                    {c.primary_sc for c in state.candidates if c.primary_sc}
                ),
            ),
            stats=AuditStats(
                duration_ms=state.snapshot.duration_ms + duration,
                llm_calls=stats.llm_calls,
                tokens_in=stats.tokens_in,
                tokens_out=stats.tokens_out,
                cost_usd=round(stats.cost_usd, 6),
                candidates_triaged=stats.candidates_triaged,
                candidates_investigated=stats.candidates_investigated,
                findings_reported=stats.findings_reported,
                abstentions=stats.abstentions,
                refutations=stats.refutations,
                axe_violations=state.snapshot.axe.get("n_violations", 0),
            ),
            normative_chunk_count=len(self.retriever.chunks),
        )


def findings_from_axe(
    snapshot: PageSnapshot,
    retriever: HybridRetriever,
    *,
    limit: int = 50,
) -> list[Finding]:
    """Converte as violacoes deterministicas do axe em achados do relatorio.

    O axe tem precisao ~1 por construcao: o achado entra com ``verified=True``
    e fonte ``axe``. Isso da ao relatorio a combinacao que o mercado espera:
    o que a automacao comprova + o que o agente descobre.
    """
    findings: list[Finding] = []
    for violation in snapshot.axe.get("violations", [])[:limit]:
        nodes = violation.get("nodes", [])
        if not nodes:
            continue
        node = nodes[0]
        targets = node.get("target") or []
        selector = targets[0] if targets else ""
        wcag_tags = violation.get("wcag_tags", [])
        sc_id = ""
        for tag in wcag_tags:
            if tag.startswith("wcag") and len(tag) > 6:
                number = tag.split("wcag")[-1]
                number = number.replace("a", "").replace("aa", "")
                sc_id = number
                break

        chunk = None
        for candidate_chunk in retriever.chunks:
            if candidate_chunk.sc_id == sc_id:
                chunk = candidate_chunk
                break

        evidence = Evidence(
            source_url=snapshot.url,
            selector=str(selector),
            dom_path=str(selector),
            html_excerpt=truncate(str(node.get("html", "")), 900),
            text_excerpt=truncate(str(node.get("failure_summary", "")), 400),
            attributes={},
            screenshot_path=snapshot.screenshots.get("full_page"),
            page_screenshot=snapshot.screenshots.get("viewport"),
            axe_rule_id=str(violation.get("id", "")),
        )
        refs: list[NormativeRef] = []
        if chunk is not None:
            refs.append(
                NormativeRef(
                    source=chunk.source,
                    sc_id=chunk.sc_id,
                    title=chunk.title,
                    level=chunk.level,
                    excerpt=truncate(chunk.text, 600),
                    url=chunk.url,
                    chunk_id=chunk.id,
                )
            )
        if not refs:
            refs.append(
                NormativeRef(
                    source="WCAG 2.2",
                    sc_id=sc_id,
                    title=str(violation.get("help", "")),
                    excerpt=truncate(str(node.get("failure_summary", "")), 400),
                    url=violation.get("help_url"),
                )
            )

        findings.append(
            Finding(
                id=stable_id("axe", str(violation.get("id")), str(selector)),
                sc_id=sc_id or "n/a",
                sc_title=str(violation.get("help", "")),
                level="A",
                severity=Severity(violation.get("impact") or "moderate")
                if violation.get("impact") in {"critical", "serious", "moderate", "minor"}
                else Severity.MODERATE,
                summary=str(violation.get("help", "")),
                detail=str(node.get("failureSummary") or violation.get("description") or ""),
                impact="",
                remediation=f"Consulte a documentacao da regra: {violation.get('help_url', '')}",
                code_fix=None,
                evidence=[evidence],
                normative_refs=refs,
                source=FindingSource.AXE,
                confidence=1.0,
                verified=True,
                verdict=Verdict.CONFIRMED,
            )
        )
    return findings
