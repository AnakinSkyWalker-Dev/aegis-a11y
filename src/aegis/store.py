"""Persistencia de relatorios.

Os relatorios sao gravados como JSON em ``.aegis/reports``. E simples de
inspecionar, versionavel e nao exige banco - o que mantem o setup do projeto
em "um comando".
"""

from __future__ import annotations

from pathlib import Path

from aegis.models import AuditReport
from aegis.utils import stable_id


class ReportStore:
    """Armazena e recupera relatorios de auditoria."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    def path_for(self, report_id: str) -> Path:
        """Caminho do arquivo JSON de um relatorio."""
        safe = "".join(char for char in report_id if char.isalnum() or char in "-_")
        return self.directory / f"{safe}.json"

    def save(self, report: AuditReport) -> Path:
        """Grava um relatorio."""
        path = self.path_for(report.id)
        path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return path

    def load(self, report_id: str) -> AuditReport | None:
        """Le um relatorio pelo id (``None`` se nao existir)."""
        path = self.path_for(report_id)
        if not path.exists():
            return None
        try:
            return AuditReport.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError:
            return None

    def list_ids(self, *, limit: int = 50) -> list[str]:
        """Lista os ids dos relatorios salvos (mais recentes primeiro)."""
        files = sorted(
            self.directory.glob("*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        return [path.stem for path in files[:limit]]

    def load_all(self, *, limit: int = 50) -> list[AuditReport]:
        """Carrega os relatorios mais recentes."""
        reports: list[AuditReport] = []
        for report_id in self.list_ids(limit=limit):
            report = self.load(report_id)
            if report is not None:
                reports.append(report)
        return reports


def new_report_id(url: str, created_at: str) -> str:
    """Gera um id estavel para um relatorio."""
    return stable_id("audit", url, created_at)
