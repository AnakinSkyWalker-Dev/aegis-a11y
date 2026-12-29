"""Mede a velocidade real dos modelos locais (CPU-only).

Responde a pergunta pratica: "quanto tempo uma auditoria leva com Ollama
local, na minha maquina, sem GPU?".
"""

from __future__ import annotations

import json
import time
import urllib.request
from typing import Any

BASE = "http://localhost:11434"

PROMPT = (
    "Voce e um auditor de acessibilidade. Para o criterio WCAG 2.4.4 (Link Purpose "
    "In Context), responda em JSON com as chaves 'violated' (booleano) e 'resumo' "
    "(texto). O link analisado tem o texto 'clique aqui' dentro de um paragrafo "
    "sobre.Frameworks de marketing digital."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "violated": {"type": "boolean"},
        "resumo": {"type": "string"},
    },
    "required": ["violated", "resumo"],
    "additionalProperties": False,
}


def call(
    model: str, payload: dict[str, Any], timeout: float = 240.0
) -> tuple[float, dict[str, Any]]:
    """Faz a chamada e mede o tempo."""
    request = urllib.request.Request(
        f"{BASE}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read())
    except Exception as exc:
        return time.perf_counter() - started, {"error": str(exc)[:200]}
    return time.perf_counter() - started, data


def main() -> int:
    """Roda a medicao."""
    models = ["qwen3:8b", "llama3.1:latest"]
    for model in models:
        print(f"\n=== {model} ===")
        elapsed, data = call(
            model,
            {
                "model": model,
                "messages": [{"role": "user", "content": PROMPT}],
                "stream": False,
                "format": SCHEMA,
                "options": {"num_predict": 200, "temperature": 0},
            },
        )
        if "error" in data:
            print(f"  erro: {data['error']}")
            continue
        content = data.get("message", {}).get("content", "")
        tokens = data.get("eval_count", 0)
        duration = data.get("total_duration", 0) / 1e9
        print(f"  tempo total : {elapsed:.2f}s")
        print(f"  tokens/s    : {tokens / duration if duration else 0:.1f}")
        print(f"  resposta    : {content.strip()[:180]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
