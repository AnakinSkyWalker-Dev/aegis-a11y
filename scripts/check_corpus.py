"""Confere o corpus normativo versionado no repositorio.

O corpus em ``corpus/corpus.jsonl`` e a base de tudo que o agente afirma:
cada trecho normativo citado no relatorio vem dai. Se a W3C mudar o
documento, a diferenca precisa aparecer no CI - nao em producao, nem em um
achado sem fonte.

Uso::

    python scripts/check_corpus.py
    python scripts/check_corpus.py --min-chunks 400 --min-sc 80
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = REPO_ROOT / "corpus" / "corpus.jsonl"

# Criterios de sucesso que o agente precisa conhecer para poder afirmar
# qualquer coisa. A cobertura zero do axe-core comeca justamente aqui.
EXPECTED_SC = {
    "1.1.1",
    "1.3.1",
    "2.1.1",
    "2.4.3",
    "2.4.4",
    "2.4.6",
    "2.4.7",
    "3.1.1",
    "3.2.1",
    "3.3.1",
    "3.3.2",
    "4.1.2",
    "4.1.3",
}


def main() -> int:
    """Valida o corpus empacotado."""
    parser = argparse.ArgumentParser(description="Confere o corpus normativo versionado.")
    parser.add_argument("--min-chunks", type=int, default=400)
    parser.add_argument("--min-sc", type=int, default=80)
    parser.add_argument("--path", type=Path, default=CORPUS_PATH)
    args = parser.parse_args()

    if not args.path.exists():
        print(f"[FALHA] corpus ausente: {args.path}")
        return 1

    chunks: list[dict[str, Any]] = []
    with args.path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                chunks.append(json.loads(line))

    sc_ids = {chunk.get("sc_id") for chunk in chunks if chunk.get("sc_id")}
    by_kind = Counter(chunk.get("kind", "?") for chunk in chunks)
    by_source = Counter(chunk.get("source", "?") for chunk in chunks)

    print(f"corpus: {args.path}")
    print(f"chunks: {len(chunks)}")
    print(f"criterios unicos: {len(sc_ids)}")
    print(f"por tipo: {dict(by_kind)}")
    print(f"por fonte: {dict(by_source)}")

    failures: list[str] = []
    if len(chunks) < args.min_chunks:
        failures.append(f"chunks {len(chunks)} < minimo {args.min_chunks}")
    if len(sc_ids) < args.min_sc:
        failures.append(f"criterios {len(sc_ids)} < minimo {args.min_sc}")

    missing = sorted(EXPECTED_SC - sc_ids)
    if missing:
        failures.append(f"criterios obrigatorios ausentes: {', '.join(missing)}")

    if failures:
        for failure in failures:
            print(f"[FALHA] {failure}")
        return 1

    print("[OK   ] corpus integro")
    return 0


if __name__ == "__main__":
    sys.exit(main())
