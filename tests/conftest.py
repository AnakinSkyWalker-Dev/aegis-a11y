"""Fixtures compartilhadas dos testes."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aegis.collect.crawler import ElementNode, PageSnapshot  # noqa: E402
from aegis.models import NormativeChunk  # noqa: E402

SIMPLE_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="utf-8"><title>Teste</title></head>
<body>
<main>
  <h1>Title</h1>
  <p>Texto.</p>
</main>
</body>
</html>
"""


@pytest.fixture
def simple_html() -> str:
    """HTML minimo e valido."""
    return SIMPLE_HTML


@pytest.fixture
def chunk_factory() -> Callable[..., NormativeChunk]:
    """Fabrica chunks normativos para testes de recuperacao."""

    def _factory(
        chunk_id: str = "c1",
        sc_id: str | None = "2.4.4",
        title: str = "Link Purpose (In Context)",
        text: str = "O proposito de cada link pode ser determinado do texto do link.",
        kind: str = "normative",
    ) -> NormativeChunk:
        return NormativeChunk(
            id=chunk_id,
            source="WCAG 2.2",
            sc_id=sc_id,
            title=title,
            kind=kind,
            text=text,
            url="https://www.w3.org/TR/WCAG22/#link-purpose-in-context",
        )

    return _factory


@pytest.fixture
def snapshot_factory() -> Callable[..., PageSnapshot]:
    """Fabrica snapshots de pagina para testes."""

    def _factory(elements: list[dict[str, Any]], **kwargs: Any) -> PageSnapshot:
        nodes = [
            ElementNode(
                index=index,
                selector=element["selector"],
                tag=element.get("tag", "div"),
                role=element.get("role", ""),
                text=element.get("text", ""),
                accessible_name=element.get("accessible_name", ""),
                attributes=element.get("attributes", {}),
                html=element.get("html", ""),
                box=element.get("box"),
                visible=element.get("visible", True),
                focusable=element.get("focusable", False),
                aria_hidden=element.get("aria_hidden", False),
                in_main=element.get("in_main", True),
                headings=element.get("headings", ""),
                lang=element.get("lang", ""),
                document_lang=element.get("document_lang", "pt-BR"),
            )
            for index, element in enumerate(elements)
        ]
        return PageSnapshot(
            url=kwargs.get("url", "https://exemplo.local/"),
            title=kwargs.get("title", "Teste"),
            lang=kwargs.get("lang", "pt-BR"),
            html=kwargs.get("html", SIMPLE_HTML),
            elements=nodes,
            focus_order=kwargs.get("focus_order", []),
            axe=kwargs.get("axe", {}),
            screenshots=kwargs.get("screenshots", {}),
        )

    return _factory
