"""Gerador deterministico de candidatos.

Antes de gastar um token com LLM, o Aegis aplica **priors deterministicas**
sobre o DOM para reduzir centenas de elementos a uma handful de candidatos
suspeitos. Isso e o que torna a auditoria viavel em custo: a triagem barata
so recebe o que ja parece errado.

As regras miram exatamente os criterios com **cobertura automatica igual a
zero** no axe-core (2.4.3 Focus Order, 2.4.4 Link Purpose, 2.4.6 Headings and
Labels, 3.3.1 Error Identification, 4.1.3 Status Message, 4.1.2 Name/Role/Value,
1.1.1 Non-text Content), que sao o gap que o agente existe para fechar.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aegis.collect.crawler import ElementNode, PageSnapshot
from aegis.utils import stable_id

# Textos de link que nao descrevem o destino.
GENERIC_LINK_TEXTS = frozenset(
    {
        "clique aqui",
        "saiba mais",
        "leia mais",
        "veja mais",
        "mais informacoes",
        "continuar",
        "continuar lendo",
        "ver mais",
        "detalhes",
        "aqui",
        "acesso",
        "link",
        "clique",
        "click here",
        "here",
        "learn more",
        "read more",
        "more",
        "details",
        "continue",
        "continue reading",
        "download",
        "baixar",
        "acesso completo",
    }
)

# Alt texts que nao descrevem a imagem.
GENERIC_ALT_TEXTS = frozenset(
    {
        "imagem",
        "foto",
        "figura",
        "picture",
        "image",
        "img",
        "icon",
        "icone",
        "logo",
        "untitled",
        "sem titulo",
        "alt",
        "teste",
        "test",
    }
)

_FOCUSABLE_TAGS = frozenset({"a", "button", "input", "select", "textarea", "area"})
_INPUT_TYPES_WITHOUT_LABEL = frozenset({"hidden", "submit", "reset", "button", "image"})


class Candidate(BaseModel):
    """Candidato a violacao, produzido por regra deterministica."""

    model_config = ConfigDict(frozen=True)

    id: str
    element_index: int
    selector: str
    kind: str = Field(description="Regra que gerou o candidato")
    suspected_sc_ids: list[str] = Field(default_factory=list)
    signal: str = Field(description="Por que o elemento foi sinalizado")
    html: str = ""
    text: str = ""
    accessible_name: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)
    box: list[float] | None = None
    context: str = Field(default="", description="Contexto textual ao redor do elemento")
    severity_hint: str = "moderate"

    @property
    def primary_sc(self) -> str:
        """Criterio principal suspeitado."""
        return self.suspected_sc_ids[0] if self.suspected_sc_ids else ""


def _has_label(element: ElementNode) -> bool:
    """O campo tem rotulo programaticamente associado?"""
    if element.attributes.get("aria-label", "").strip():
        return True
    if element.attributes.get("aria-labelledby", "").strip():
        return True
    if element.attributes.get("title", "").strip():
        return True
    if element.attributes.get("id", "").strip():
        return True  # pode existir um <label for="id"> - verificado no agente
    return bool(element.accessible_name.strip())


def _generic(text: str) -> bool:
    """O texto e generico demais para descrever o destino?"""
    normalized = re.sub(r"\s+", " ", text).strip().lower().rstrip(".")
    if not normalized:
        return True
    return normalized in GENERIC_LINK_TEXTS


def _generic_alt(alt: str) -> bool:
    """O texto alternativo e generico?"""
    normalized = re.sub(r"\s+", " ", alt).strip().lower()
    if not normalized:
        return True
    if normalized in GENERIC_ALT_TEXTS:
        return True
    # Nome de arquivo como alt ("logo-2024.png").
    return bool(re.fullmatch(r"[\w\-]+\.(png|jpe?g|gif|svg|webp)", normalized))


def _heading_level(tag: str) -> int:
    """Nivel numerico de um titulo (h1..h6)."""
    match = re.fullmatch(r"h([1-6])", tag.lower())
    return int(match.group(1)) if match else 0


def _context_window(elements: list[ElementNode], index: int, radius: int = 2) -> str:
    """Texto ao redor do elemento, para dar contexto ao agente."""
    parts: list[str] = []
    for offset in range(max(0, index - radius), min(len(elements), index + radius + 1)):
        if offset == index:
            continue
        text = elements[offset].text.strip()
        if text:
            parts.append(text[:160])
    return " | ".join(parts)


def _make_candidate(
    element: ElementNode,
    *,
    kind: str,
    sc_ids: list[str],
    signal: str,
    context: str,
    severity: str = "moderate",
) -> Candidate:
    """Monta um candidato a partir de um elemento sinalizado."""
    return Candidate(
        id=stable_id("cand", element.selector, kind),
        element_index=element.index,
        selector=element.selector,
        kind=kind,
        suspected_sc_ids=sc_ids,
        signal=signal,
        html=element.html,
        text=element.text,
        accessible_name=element.accessible_name,
        attributes=element.attributes,
        box=element.box,
        context=context,
        severity_hint=severity,
    )


def generate_candidates(snapshot: PageSnapshot) -> list[Candidate]:
    """Executa todas as regras deterministicas e devolve os candidatos."""
    elements = snapshot.elements
    candidates: list[Candidate] = []
    seen: set[tuple[str, str]] = set()

    def add(candidate: Candidate) -> None:
        key = (candidate.selector, candidate.kind)
        if key in seen:
            return
        seen.add(key)
        candidates.append(candidate)

    # --- 1.1.1 Non-text Content -------------------------------------------
    for element in elements:
        if not element.is_image:
            continue
        alt = element.attributes.get("alt")
        if alt is None:
            add(
                _make_candidate(
                    element,
                    kind="image_missing_alt",
                    sc_ids=["1.1.1"],
                    signal="Imagem sem atributo alt.",
                    context=_context_window(elements, element.index),
                    severity="serious",
                )
            )
        elif alt.strip() == "":
            # alt="" explicito marca imagem decorativa: isso e CONFORME.
            continue
        elif element.attributes.get("role", "").lower() in {"presentation", "none"}:
            continue
        elif _generic_alt(alt):
            add(
                _make_candidate(
                    element,
                    kind="image_generic_alt",
                    sc_ids=["1.1.1"],
                    signal=f"Texto alternativo generico: '{alt}'.",
                    context=_context_window(elements, element.index),
                    severity="moderate",
                )
            )

    # --- 2.4.4 Link Purpose (In Context) ----------------------------------
    for element in elements:
        if not element.is_link:
            continue
        name = element.accessible_name or element.text
        if _generic(name):
            add(
                _make_candidate(
                    element,
                    kind="link_generic_purpose",
                    sc_ids=["2.4.4"],
                    signal=f"Link com texto nao descritivo: '{name[:60]}'.",
                    context=_context_window(elements, element.index),
                    severity="serious",
                )
            )

    # --- 3.3.2 / 1.3.1 / 4.1.2 rotulos de formulario ------------------------
    for element in elements:
        if not element.is_form_field:
            continue
        field_type = element.attributes.get("type", "").lower()
        if field_type in _INPUT_TYPES_WITHOUT_LABEL:
            continue
        if not _has_label(element):
            add(
                _make_candidate(
                    element,
                    kind="unlabeled_field",
                    sc_ids=["3.3.2", "1.3.1", "4.1.2"],
                    signal="Campo de formulario sem rotulo programaticamente associado.",
                    context=_context_window(elements, element.index),
                    severity="critical",
                )
            )
        elif element.attributes.get("placeholder", "").strip() and not element.accessible_name:
            add(
                _make_candidate(
                    element,
                    kind="placeholder_as_label",
                    sc_ids=["3.3.2"],
                    signal="Campo usa placeholder como unica indicacao visual.",
                    context=_context_window(elements, element.index),
                    severity="serious",
                )
            )

    # --- 4.1.2 controles sem nome acessivel --------------------------------
    for element in elements:
        if element.tag not in {"button", "a", "select", "textarea"}:
            continue
        if element.is_link:
            continue
        if not element.accessible_name.strip() and not element.attributes.get("aria-label"):
            add(
                _make_candidate(
                    element,
                    kind="control_without_name",
                    sc_ids=["4.1.2"],
                    signal="Controle interativo sem nome acessivel.",
                    context=_context_window(elements, element.index),
                    severity="critical",
                )
            )

    # --- 1.3.1 / 2.4.6 hierarquia de titulos --------------------------------
    previous_level = 0
    for element in elements:
        level = _heading_level(element.tag)
        if not level:
            continue
        if previous_level and level > previous_level + 1:
            add(
                _make_candidate(
                    element,
                    kind="heading_level_skip",
                    sc_ids=["1.3.1", "2.4.6"],
                    signal=f"Salto na hierarquia de titulos: h{previous_level} -> h{level}.",
                    context=_context_window(elements, element.index),
                    severity="moderate",
                )
            )
        if not element.text.strip():
            add(
                _make_candidate(
                    element,
                    kind="empty_heading",
                    sc_ids=["2.4.6"],
                    signal="Titulo vazio.",
                    context=_context_window(elements, element.index),
                    severity="moderate",
                )
            )
        previous_level = level

    # --- 4.1.2 ids duplicados ----------------------------------------------
    # A WCAG 2.2 removeu o 4.1.1 (Parsing). Com id duplicado, o que quebra e
    # o nome acessivel do campo (o `for` do rotulo fica ambiguo): o criterio
    # vigente e 4.1.2 (Name, Role, Value).
    id_counter: Counter[str] = Counter()
    for element in elements:
        element_id = element.attributes.get("id", "").strip()
        if element_id:
            id_counter[element_id] += 1
    for element in elements:
        element_id = element.attributes.get("id", "").strip()
        if element_id and id_counter[element_id] > 1:
            add(
                _make_candidate(
                    element,
                    kind="duplicate_id",
                    sc_ids=["4.1.2"],
                    signal=f"Id duplicado na pagina: '{element_id}'.",
                    context=_context_window(elements, element.index),
                    severity="serious",
                )
            )

    # --- 2.4.3 / 4.1.2 foco -------------------------------------------------
    dom_order = {
        element.selector: index for index, element in enumerate(elements) if element.focusable
    }
    for step in snapshot.focus_order:
        focused = snapshot.element_by_selector(step.selector)
        if focused is None:
            continue
        if focused.aria_hidden:
            add(
                _make_candidate(
                    focused,
                    kind="focusable_in_aria_hidden",
                    sc_ids=["4.1.2", "2.4.3"],
                    signal="Elemento focavel dentro de aria-hidden.",
                    context=_context_window(elements, focused.index),
                    severity="serious",
                )
            )
        tabindex = focused.attributes.get("tabindex", "").strip()
        if tabindex.isdigit() and int(tabindex) > 0:
            add(
                _make_candidate(
                    element,
                    kind="positive_tabindex",
                    sc_ids=["2.4.3"],
                    signal=f"tabindex positivo ({tabindex}) que reordena a sequencia de foco.",
                    context=_context_window(elements, element.index),
                    severity="serious",
                )
            )

    # --- 2.4.3 ordem de foco x ordem do DOM ---------------------------------
    if len(snapshot.focus_order) > 1 and dom_order:
        dom_positions = [
            dom_order.get(step.selector, -1)
            for step in snapshot.focus_order
            if step.selector in dom_order
        ]
        inversions = sum(
            1
            for index in range(len(dom_positions) - 1)
            for other in range(index + 1, len(dom_positions))
            if dom_positions[index] > dom_positions[other]
        )
        if inversions > 0 and len(dom_positions) >= 3:
            focusable_without_order = [
                step for step in snapshot.focus_order if step.selector not in dom_order
            ]
            if focusable_without_order:
                step = focusable_without_order[0]
                mismatched = snapshot.element_by_selector(step.selector)
                if mismatched is not None:
                    add(
                        _make_candidate(
                            mismatched,
                            kind="focus_order_mismatch",
                            sc_ids=["2.4.3", "2.1.1"],
                            signal=(
                                "Sequencia de foco difere da ordem do DOM "
                                f"({inversions} inversoes detectadas)."
                            ),
                            context=_context_window(elements, mismatched.index),
                            severity="serious",
                        )
                    )

    # --- 3.1.1 idioma da pagina ---------------------------------------------
    if not snapshot.lang.strip():
        for element in elements[:1]:
            add(
                _make_candidate(
                    element,
                    kind="missing_document_lang",
                    sc_ids=["3.1.1"],
                    signal="Elemento <html> sem atributo lang.",
                    context="",
                    severity="serious",
                )
            )

    # --- 4.1.3 mensagens de status ------------------------------------------
    for element in elements:
        live = element.attributes.get("aria-live", "").strip()
        role = element.attributes.get("role", "").strip().lower()
        if (live or role in {"status", "alert", "log"}) and not element.text.strip():
            add(
                _make_candidate(
                    element,
                    kind="empty_status_message",
                    sc_ids=["4.1.3"],
                    signal=f"Regiao de status ({role or live}) sem conteudo perceptivel.",
                    context=_context_window(elements, element.index),
                    severity="moderate",
                )
            )

    return candidates


def summarize_candidates(candidates: list[Candidate]) -> dict[str, Any]:
    """Resumo dos candidatos por criterio e por regra."""
    by_sc: Counter[str] = Counter()
    by_kind: Counter[str] = Counter()
    for candidate in candidates:
        by_kind[candidate.kind] += 1
        for sc_id in candidate.suspected_sc_ids:
            by_sc[sc_id] += 1
    return {
        "total": len(candidates),
        "by_criterion": dict(by_sc.most_common()),
        "by_kind": dict(by_kind.most_common()),
    }
