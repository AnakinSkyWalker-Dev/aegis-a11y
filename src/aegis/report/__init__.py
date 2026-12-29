"""Geracao de relatorios: HTML estatico e SARIF."""

from __future__ import annotations

from aegis.report.html import render_html_report
from aegis.report.sarif import to_sarif

__all__ = ["render_html_report", "to_sarif"]
