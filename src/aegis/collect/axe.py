"""Integracao com o axe-core.

O axe-core e o motor deterministico de referencia do ecossistema. O Aegis o usa
como **baseline**: o que o axe acusa, o Aegis confirma (precisao ~1 por
construcao). O que o axe nao cobre - 42,62% dos problemas reais, segundo o
relatorio de cobertura da Deque - e onde o agente entra.

O bundle e obtido do ``node_modules`` local quando existe; caso contrario, e
baixado uma vez e cacheado em ``.aegis/vendor/``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from aegis.logging import get_logger

log = get_logger(__name__)

AXE_CDN_URL = "https://cdnjs.cloudflare.com/ajax/libs/axe-core/{version}/axe.min.js"
AXE_VERSION = "4.10.2"

# Tags WCAG 2.2 executadas por padrao (niveis A e AA).
DEFAULT_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "wcag22a"]


def _candidate_paths() -> list[Path]:
    """Locais onde o bundle do axe-core pode estar."""
    project_root = Path(__file__).resolve().parents[3]
    return [
        project_root / "node_modules" / "axe-core" / "axe.min.js",
        project_root / ".aegis" / "vendor" / "axe.min.js",
    ]


def ensure_axe_bundle(*, version: str = AXE_VERSION, vendor_dir: Path | None = None) -> Path:
    """Garante um bundle local do axe-core, baixando se necessario."""
    for candidate in _candidate_paths():
        if candidate.exists() and candidate.stat().st_size > 1000:
            return candidate

    target_dir = vendor_dir or (Path(__file__).resolve().parents[3] / ".aegis" / "vendor")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "axe.min.js"

    url = AXE_CDN_URL.format(version=version)
    log.info("axe.downloading", url=url)
    response = httpx.get(url, timeout=60.0, follow_redirects=True)
    response.raise_for_status()
    target.write_text(response.text, encoding="utf-8")
    log.info("axe.downloaded", path=str(target), bytes=len(response.text))
    return target


class AxeRunner:
    """Executa o axe-core dentro de uma pagina do Playwright."""

    def __init__(self, bundle_path: Path | None = None, *, tags: list[str] | None = None) -> None:
        self.bundle_path = bundle_path or ensure_axe_bundle()
        self.tags = tags or DEFAULT_TAGS

    async def run(self, page: Any) -> dict[str, Any]:
        """Roda o axe e devolve o resultado normalizado."""
        await page.add_script_tag(path=str(self.bundle_path))
        options = {
            "runOnly": {"type": "tag", "values": self.tags},
            "resultTypes": ["violations", "incomplete", "passes"],
        }
        raw = await page.evaluate("async (options) => await axe.run(document, options)", options)
        return self._normalize(raw)

    @staticmethod
    def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
        """Normaliza o payload do axe em um formato estavel."""
        violations: list[dict[str, Any]] = []
        for violation in raw.get("violations", []):
            nodes: list[dict[str, Any]] = []
            for node in violation.get("nodes", []):
                nodes.append(
                    {
                        "target": node.get("target", []),
                        "html": (node.get("html") or "")[:1000],
                        "failure_summary": (node.get("failureSummary") or "")[:800],
                        "impact": node.get("impact"),
                        "any": [check.get("message") for check in node.get("any", [])],
                        "none": [check.get("message") for check in node.get("none", [])],
                    }
                )
            violations.append(
                {
                    "id": violation.get("id"),
                    "impact": violation.get("impact"),
                    "description": violation.get("description"),
                    "help": violation.get("help"),
                    "help_url": violation.get("helpUrl"),
                    "tags": violation.get("tags", []),
                    "wcag_tags": [
                        tag for tag in violation.get("tags", []) if tag.startswith("wcag")
                    ],
                    "nodes": nodes,
                }
            )

        incomplete: list[dict[str, Any]] = []
        for item in raw.get("incomplete", []):
            incomplete.append(
                {
                    "id": item.get("id"),
                    "impact": item.get("impact"),
                    "description": item.get("description"),
                    "help": item.get("help"),
                    "help_url": item.get("helpUrl"),
                    "nodes": [
                        {
                            "target": node.get("target", []),
                            "html": (node.get("html") or "")[:600],
                            "failure_summary": (node.get("failureSummary") or "")[:400],
                        }
                        for node in item.get("nodes", [])[:5]
                    ],
                }
            )

        return {
            "violations": violations,
            "incomplete": incomplete,
            "n_passes": len(raw.get("passes", [])),
            "n_violations": len(violations),
            "n_incomplete": len(incomplete),
        }

    @staticmethod
    def dumps(result: dict[str, Any]) -> str:
        """Serializa o resultado (util para logs e artefatos)."""
        return json.dumps(result, ensure_ascii=False, indent=2)
