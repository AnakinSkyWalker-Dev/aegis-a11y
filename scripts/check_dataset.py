"""Confere a integridade do conjunto golden.

Duas invariantes, ambas verificadas com o navegador de verdade:

1. As paginas de controle (sem violacao esperada) nao produzem **nenhuma**
   violacao do axe-core nem **nenhum** candidato deterministico. Se uma pagina
   "limpa" tem problema, a metrica de falso positivo mede o dataset - e nao o
   agente.
2. Cada caso com violacao esperada produz ao menos um candidato deterministico
   ou uma violacao do axe: caso contrario o caso nao esta medindo nada.

Esta verificacao pegou um bug real do coletor: o nome acessivel de
``<textarea>`` e ``<select>`` nao era resolvido, a regra de 4.1.2 disparava em
19 dos 21 casos e o agente reportava violacao em pagina limpa.

Uso::

    python scripts/check_dataset.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.dataset import load_cases  # noqa: E402

from aegis.agent.candidates import generate_candidates  # noqa: E402
from aegis.collect.crawler import PageCollector  # noqa: E402

GOLDEN = REPO_ROOT / "evals" / "datasets" / "golden" / "synthetic.jsonl"


def main() -> int:
    """Verifica o conjunto golden e sai com codigo 1 se algo estiver errado."""
    cases = load_cases(GOLDEN)
    collector = PageCollector(wait_until="load")
    failures: list[str] = []

    for case in cases:
        if not case.page_html:
            print(f"ERRO: caso {case.id} sem HTML local")
            return 2
        try:
            snapshot = asyncio.run(
                collector.capture_html(case.page_html, url=case.url),
            )
        except Exception as exc:  # pragma: no cover - navegador ausente
            print(f"ERRO: navegador indisponível ({exc})")
            return 2

        axe_violations = int(snapshot.axe.get("n_violations", 0))
        candidates = generate_candidates(snapshot)

        if not case.expected_sc_ids:
            if axe_violations:
                failures.append(
                    f"{case.id}: página de controle com {axe_violations} violação(ões) do axe",
                )
            if candidates:
                kinds = ", ".join(sorted({c.kind for c in candidates}))
                failures.append(f"{case.id}: página de controle com candidato(s): {kinds}")
        elif not candidates and not axe_violations:
            failures.append(
                f"{case.id}: caso com violação esperada mas sem candidato nem violação do axe",
            )

        detected = sorted({sc for candidate in candidates for sc in candidate.suspected_sc_ids})
        print(
            f"{case.id}: esperado={case.expected_sc_ids} "
            f"candidatos={len(candidates)} axe={axe_violations} detectados={detected}",
        )

    print()
    if failures:
        print("FALHAS:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(f"OK: {len(cases)} casos conferidos")
    print(json.dumps({"cases": len(cases), "failures": 0}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
