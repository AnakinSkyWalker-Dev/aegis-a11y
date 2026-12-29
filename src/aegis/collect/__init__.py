"""Coleta: crawler, DOM e axe-core."""

from __future__ import annotations

from aegis.collect.axe import AxeRunner, ensure_axe_bundle
from aegis.collect.crawler import PageCollector, PageSnapshot

__all__ = ["AxeRunner", "PageCollector", "PageSnapshot", "ensure_axe_bundle"]
