"""Grafo do agente (LangGraph).

Fluxo: ``triagem -> investigacao -> verificacao -> decisao``.

O grafo existe por tres motivos praticos:

1. **Checkpointer** - cada etapa pode ser retomada, e o estado completo fica
   inspecionavel (essencial para auditar um sistema de IA).
2. **Human-in-the-loop** - opcional: com checkpointer configurado, o grafo pode
   pausar antes de publicar achados para revisao humana.
3. **Funcao por etapa** - cada no e isolado, testavel e substituivel. Trocar o
   modelo de um estagio nao toca nos outros.
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from aegis.agent.nodes import AuditAgent, AuditState, findings_from_axe
from aegis.collect.crawler import PageSnapshot
from aegis.logging import get_logger
from aegis.models import AuditReport, Finding

log = get_logger(__name__)


class GraphState(TypedDict, total=False):
    """Estado do grafo (um unico canal com o estado rico da auditoria)."""

    audit: AuditState


def _make_nodes(agent: AuditAgent, *, human_review: bool) -> dict[str, Any]:
    """Cria as funcoes de cada no do grafo."""

    def triage(state: GraphState) -> GraphState:
        audit_state = state["audit"]
        agent.triage(audit_state)
        return {"audit": audit_state}

    def investigate(state: GraphState) -> GraphState:
        audit_state = state["audit"]
        agent.investigate(audit_state)
        return {"audit": audit_state}

    def verify(state: GraphState) -> GraphState:
        audit_state = state["audit"]
        agent.verify(audit_state)
        return {"audit": audit_state}

    def decide(state: GraphState) -> GraphState:
        audit_state = state["audit"]
        if human_review:
            # Pausa o grafo para revisao humana antes de emitir os achados.
            approval = interrupt(
                {
                    "pergunta": "Aprovar os achados propostos?",
                    "candidatos": len(audit_state.selected),
                    "achados_propostos": len(audit_state.investigations),
                }
            )
            if isinstance(approval, dict) and approval.get("reject"):
                for item in audit_state.investigations:
                    audit_state.investigations.remove(item)
        agent.decide(audit_state)
        return {"audit": audit_state}

    return {
        "triage": triage,
        "investigate": investigate,
        "verify": verify,
        "decide": decide,
    }


class AuditGraph:
    """Fachada do grafo: executa a auditoria completa de uma pagina."""

    def __init__(
        self,
        *,
        agent: AuditAgent,
        checkpointer: Any | None = None,
        human_review: bool = False,
        include_axe_findings: bool = True,
    ) -> None:
        self.agent = agent
        self.checkpointer = checkpointer
        self.human_review = human_review and checkpointer is not None
        self.include_axe_findings = include_axe_findings
        self._graph = self._build()

    def _build(self) -> Any:
        """Monta o grafo compilado."""
        nodes = _make_nodes(self.agent, human_review=self.human_review)
        builder = StateGraph(GraphState)
        builder.add_node("triage", nodes["triage"])
        builder.add_node("investigate", nodes["investigate"])
        builder.add_node("verify", nodes["verify"])
        builder.add_node("decide", nodes["decide"])

        builder.add_edge(START, "triage")
        builder.add_edge("triage", "investigate")
        builder.add_edge("investigate", "verify")
        builder.add_edge("verify", "decide")
        builder.add_edge("decide", END)

        kwargs: dict[str, Any] = {}
        if self.checkpointer is not None:
            kwargs["checkpointer"] = self.checkpointer
        return builder.compile(**kwargs)

    def run(self, snapshot: PageSnapshot, *, thread_id: str | None = None) -> AuditReport:
        """Executa a auditoria completa e devolve o relatorio."""
        audit_state = AuditState(snapshot=snapshot)
        config: dict[str, Any] = {}
        if thread_id and self.checkpointer is not None:
            config["configurable"] = {"thread_id": thread_id}

        self._graph.invoke({"audit": audit_state}, config=config)

        report = self.agent.build_report(audit_state)
        if self.include_axe_findings:
            axe_findings = findings_from_axe(snapshot, self.agent.retriever)
            agent_findings = [f for f in report.findings if f.source == "agent"]
            # AuditStats e frozen: o relatorio e reconstruido, nunca mutado.
            report = report.model_copy(
                update={
                    "findings": [*axe_findings, *agent_findings],
                    "stats": report.stats.model_copy(update={"axe_violations": len(axe_findings)}),
                }
            )
        return report


def build_audit_graph(
    *,
    agent: AuditAgent,
    checkpointer: Any | None = None,
    human_review: bool = False,
) -> AuditGraph:
    """Fabrica o grafo de auditoria."""
    return AuditGraph(
        agent=agent,
        checkpointer=checkpointer,
        human_review=human_review,
    )


def merge_findings(*groups: list[Finding]) -> list[Finding]:
    """Une grupos de achados removendo duplicatas por (selector, criterio)."""
    merged: dict[tuple[str, str], Finding] = {}
    for group in groups:
        for finding in group:
            key = (
                finding.evidence[0].selector if finding.evidence else finding.id,
                finding.sc_id,
            )
            merged.setdefault(key, finding)
    return list(merged.values())
