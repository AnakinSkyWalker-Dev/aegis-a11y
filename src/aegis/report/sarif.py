"""Exportacao SARIF 2.1.0 (GitHub code scanning).

SARIF e o formato que faz o resultado da auditoria aparecer na aba
*Security* do repositorio - o que transforma "achei 12 problemas" em
"12 problemas visiveis para qualquer pessoa que abrir o repo".
"""

from __future__ import annotations

from typing import Any

from aegis.models import AuditReport, Finding

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

_SEVERITY_TO_LEVEL = {
    "blocker": "error",
    "critical": "error",
    "serious": "error",
    "moderate": "warning",
    "minor": "note",
}


def _rule_for(finding: Finding) -> dict[str, Any]:
    """Regra SARIF para o criterio de sucesso do achado."""
    return {
        "id": f"wcag-{finding.sc_id}",
        "name": finding.sc_title or f"WCAG {finding.sc_id}",
        "shortDescription": {"text": finding.summary},
        "fullDescription": {"text": finding.detail},
        "helpUri": next(
            (ref.url for ref in finding.normative_refs if ref.url),
            "https://www.w3.org/WAI/WCAG22/Understanding/",
        ),
        "properties": {
            "tags": ["wcag", "wcag22", "accessibility", f"level-{finding.level.lower()}"],
            "conformanceLevel": finding.level,
        },
    }


def _location_for(finding: Finding) -> dict[str, Any]:
    """Localizacao logica do achado (URL + seletor CSS)."""
    evidence = finding.evidence[0] if finding.evidence else None
    region: dict[str, Any] = {}
    if evidence is not None:
        region["snippet"] = {"text": evidence.html_excerpt}
    return {
        "physicalLocation": {
            "artifactLocation": {
                "uri": evidence.source_url if evidence else finding.id,
                "index": 0,
            },
            **({"region": region} if region else {}),
        },
        **(
            {"logicalLocations": [{"fullyQualifiedName": evidence.selector}]}
            if evidence is not None
            else {}
        ),
    }


def to_sarif(report: AuditReport, *, tool_name: str = "aegis-a11y") -> dict[str, Any]:
    """Converte um relatorio em documento SARIF 2.1.0."""
    rules: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for finding in report.findings:
        rule = _rule_for(finding)
        rule_id = rule["id"]
        if rule_id not in rules:
            rules[rule_id] = rule
        results.append(
            {
                "ruleId": rule_id,
                "level": _SEVERITY_TO_LEVEL.get(finding.severity, "warning"),
                "message": {
                    "text": f"[WCAG {finding.sc_id} / {finding.level}] {finding.summary}\n\n"
                    f"{finding.detail}\n\nCorreção: {finding.remediation}"
                },
                "locations": [_location_for(finding)],
                "partialFingerprints": {
                    "aegisFindingId": finding.id,
                    "aegisCriterion": finding.sc_id,
                },
                "properties": {
                    "confidence": finding.confidence,
                    "verified": finding.verified,
                    "source": finding.source,
                    "severity": finding.severity,
                },
            }
        )

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": tool_name,
                        "informationUri": "https://github.com/AnakinSkyWalker-Dev/aegis-a11y",
                        "version": "0.1.0",
                        "rules": list(rules.values()),
                    }
                },
                "results": results,
                "automationDetails": {"id": f"aegis/{report.id}"},
                "invocations": [
                    {
                        "executionSuccessful": True,
                        "endTimeUtc": report.created_at.isoformat(),
                    }
                ],
            }
        ],
    }
