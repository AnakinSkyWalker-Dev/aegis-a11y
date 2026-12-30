"""Gera as tabelas de metricas da documentacao a partir do artefato JSON.

O README e `docs/evals.md` publicam numeros de avaliacao. Digitar esses numeros
a mao e a porta de entrada para numeros desatualizados no repositorio. Este
script le o JSON produzido pelo harness (`evals/run_eval.py --json`) e escreve o
markdown correspondente - opcionalmente injetando o bloco entre marcadores de
um arquivo de documentacao.

Uso::

    python scripts/render_metrics.py .aegis/eval-final.json
    python scripts/render_metrics.py .aegis/eval-final.json \\
        --inject docs/evals.md --between MEDICAO-B

Os marcadores no arquivo alvo tem a forma ``<!-- NOME:INICIO -->`` e
``<!-- NOME:FIM -->``; o conteudo entre eles e substituido.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Rotulos e formato de cada metrica, na ordem em que aparecem no relatorio.
METRIC_LABELS: dict[str, tuple[str, str]] = {
    "precision_por_criterio": ("Precision por critério", "ratio"),
    "recall_por_criterio": ("Recall por critério", "ratio"),
    "f1_por_criterio": ("F1 por critério", "ratio"),
    "recall_por_caso": ("Recall por caso", "ratio"),
    "taxa_de_falso_positivo": ("Taxa de falso positivo", "ratio"),
    "taxa_de_abstencao": ("Taxa de abstenção", "ratio"),
    "taxa_de_alucinacao": ("Taxa de alucinação", "ratio"),
    "falhas_tecnicas": ("Falhas técnicas do provider", "decimal"),
    "ece": ("ECE", "ratio"),
    "custo_por_pagina_usd": ("Custo por página (US$)", "usd"),
    "latencia_media_ms": ("Latência por página", "seconds"),
    "chamadas_llm_por_pagina": ("Chamadas de LLM por página", "decimal"),
}

CRITERION_TITLES: dict[str, str] = {
    "1.1.1": "Non-text Content",
    "1.3.1": "Info and Relationships",
    "2.4.3": "Focus Order",
    "2.4.4": "Link Purpose (In Context)",
    "2.4.6": "Headings and Labels",
    "3.1.1": "Language of Page",
    "3.3.2": "Labels or Instructions",
    "4.1.2": "Name, Role, Value",
    "4.1.3": "Status Messages",
}

# Metricas cujo limiar e um teto: passar significa ficar abaixo do valor.
LOWER_IS_BETTER = {"taxa_de_falso_positivo", "taxa_de_alucinacao"}


def _number(value: float, kind: str) -> str:
    """Formata um numero no padrao pt-BR usado na documentacao."""
    if kind == "usd":
        return f"US$ {value:.4f}".replace(".", ",")
    if kind == "seconds":
        return f"{value / 1000:.1f} s".replace(".", ",")
    if kind == "decimal":
        return f"{value:.1f}".replace(".", ",")
    return f"{value:.2f}".replace(".", ",")


def _threshold(value: float | None, name: str = "") -> str:
    """Formata o limiar do gate, com o sinal correto por direcao."""
    if value is None:
        return "-"
    sign = "≤" if name in LOWER_IS_BETTER else "≥"
    return f"{sign} {value:.2f}".replace(".", ",")


def _metric(report: dict[str, Any], name: str) -> dict[str, Any] | None:
    for metric in report.get("metrics", []):
        if not isinstance(metric, dict):
            continue
        if metric.get("name") == name:
            return metric
    return None


def _detail(metric: dict[str, Any] | None, key: str) -> float | None:
    if not metric:
        return None
    value = metric.get("detail", {}).get(key)
    return float(value) if isinstance(value, (int, float)) else None


def render_summary(report: dict[str, Any]) -> str:
    """Monta o bloco markdown com as metricas agregadas."""
    lines = [
        "| Métrica | Valor | Limiar | Estado |",
        "|---|---|---|---|",
    ]
    for name, (label, kind) in METRIC_LABELS.items():
        metric = _metric(report, name)
        if metric is None:
            continue
        value = float(metric["value"])
        threshold = metric.get("threshold")
        passed = metric.get("passed")
        if passed is True:
            state = "**OK**"
        elif passed is False:
            state = "abaixo"
        else:
            state = "-"
        lines.append(
            f"| {label} | {_number(value, kind)} | {_threshold(threshold, name)} | {state} |"
        )
    return "\n".join(lines)


def render_criteria(report: dict[str, Any]) -> str:
    """Monta o bloco markdown com as metricas por criterio de sucesso."""
    per_criterion: dict[str, Any] = report.get("per_criterion", {})
    rows = sorted(
        per_criterion.items(),
        key=lambda item: (-float(item[1].get("f1", 0.0)), item[0]),
    )
    lines = [
        "| Critério | Precision | Recall | F1 | Casos |",
        "|---|---|---|---|---|",
    ]
    for sc_id, values in rows:
        support = int(float(values.get("support", 0.0)))
        if support == 0:
            continue
        title = CRITERION_TITLES.get(sc_id, "")
        name = f"{sc_id} {title}".strip()
        precision = _number(float(values.get("precision", 0.0)), "ratio")
        recall = _number(float(values.get("recall", 0.0)), "ratio")
        f1_raw = float(values.get("f1", 0.0))
        f1 = _number(f1_raw, "ratio")
        if f1_raw >= 1.0:
            f1 = f"**{f1}**"
        lines.append(f"| {name} | {precision} | {recall} | {f1} | {support} |")
    return "\n".join(lines)


def render_context(report: dict[str, Any]) -> str:
    """Monta as frases de contexto com os numeros de apoio."""
    cases = int(report.get("n_cases", 0))
    evaluated = int(report.get("n_cases_evaluated", 0))
    duration = float(report.get("duration_ms", 0.0)) / 1000.0
    errors = report.get("errors", [])
    model = report.get("model_system", "")

    abstention = _metric(report, "taxa_de_abstencao")
    decisions = _detail(abstention, "decisoes")
    abstentions = _detail(abstention, "abstencoes")

    hallucination = _metric(report, "taxa_de_alucinacao")
    achados = _detail(hallucination, "achados")
    alucinacoes = _detail(hallucination, "alucinacoes")

    false_positive = _metric(report, "taxa_de_falso_positivo")
    limpos = _detail(false_positive, "n")

    case_recall = _metric(report, "recall_por_caso")
    n_violation = _detail(case_recall, "n")

    parts = [
        f"Modelo sob teste: `{model}`.",
        f"Casos: **{cases}** ({evaluated} avaliados, {len(errors)} erro de execução).",
        f"Tempo total: **{duration:.1f} s**.".replace(".", ","),
    ]
    if decisions is not None and abstentions is not None:
        parts.append(f"Abstenção: **{int(abstentions)} de {int(decisions)} decisões**.")
    if achados is not None:
        parts.append(f"Alucinação: **{int(alucinacoes or 0)} de {int(achados)} achados**.")
    if limpos is not None:
        parts.append(f"Casos limpos no controle: **{int(limpos)}**.")
    if n_violation is not None:
        parts.append(f"Casos com violação: **{int(n_violation)}**.")
    return " ".join(parts)


def inject(target: Path, block: str, between: str) -> None:
    """Substitui o conteudo entre os marcadores ``NOME:INICIO`` e ``NOME:FIM``."""
    text = target.read_text(encoding="utf-8")
    start_marker = f"<!-- {between}:INICIO -->"
    end_marker = f"<!-- {between}:FIM -->"
    start = text.find(start_marker)
    end = text.find(end_marker)
    if start == -1 or end == -1:
        raise SystemExit(f"marcadores {between}:INICIO/FIM nao encontrados em {target}")
    if end < start:
        raise SystemExit(f"marcadores fora de ordem em {target}")
    new_text = f"{text[: start + len(start_marker)]}\n\n{block}\n\n{text[end:]}"
    target.write_text(new_text, encoding="utf-8")


def main() -> int:
    """Ponto de entrada de linha de comando."""
    # O console do Windows costuma abrir em cp1252, que nao comporta os
    # caracteres usados nas tabelas (>=, <=, acentos): forca UTF-8 na saida.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Renderiza metricas de avaliacao em markdown.")
    parser.add_argument("report", type=Path, help="Artefato JSON gerado pelo harness.")
    parser.add_argument(
        "--inject",
        type=Path,
        default=None,
        help="Arquivo markdown onde o bloco sera injetado.",
    )
    parser.add_argument(
        "--between",
        default="METRICAS",
        help="Nome dos marcadores alvo (ex.: MEDICAO-B).",
    )
    parser.add_argument(
        "--com-criterios",
        action="store_true",
        help="Acrescenta a tabela por criterio de sucesso.",
    )
    args = parser.parse_args()

    report = json.loads(args.report.read_text(encoding="utf-8"))
    blocks = [render_context(report), render_summary(report)]
    if args.com_criterios:
        blocks.append(render_criteria(report))
    block = "\n\n".join(blocks)

    if args.inject:
        inject(args.inject, block, args.between)
        print(f"bloco injetado em {args.inject} ({args.between})")
    else:
        print(block)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
