"""Probe rapido das capacidades do Ollama local.

Verifica, para cada modelo instalado: chat, structured output (json_schema) e
suporte a imagem.
"""

from __future__ import annotations

import base64
import io
import json
import urllib.request
from typing import Any

BASE = "http://localhost:11434"

MODELS = [
    "qwen3:8b",
    "llama3.1:latest",
    "glm-4.7-flash:latest",
    "glm-5:cloud",
    "minimax-m2.5:cloud",
]

SCHEMA = {
    "type": "object",
    "properties": {
        "sc_id": {"type": "string"},
        "violated": {"type": "boolean"},
        "resumo": {"type": "string"},
    },
    "required": ["sc_id", "violated", "resumo"],
    "additionalProperties": False,
}


def _png() -> bytes:
    from PIL import Image

    image = Image.new("RGB", (2, 2))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((1, 0), (0, 255, 0))
    image.putpixel((0, 1), (0, 0, 255))
    image.putpixel((1, 1), (255, 255, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def post(path: str, payload: dict[str, Any], timeout: float = 180.0) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(
        f"{BASE}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status.status_code if hasattr(response, "status") else 200, json.loads(
                response.read()
            )
    except urllib.error.HTTPError as exc:
        return exc.code, {"error": exc.read().decode("utf-8", "replace")[:220]}
    except Exception as exc:
        return 0, {"error": str(exc)[:220]}


def main() -> int:
    """Executa o probe."""
    try:
        with urllib.request.urlopen(f"{BASE}/api/tags", timeout=10) as response:
            tags = json.loads(response.read())
        installed = {model["name"] for model in tags.get("models", [])}
    except Exception as exc:
        print(f"Ollama indisponivel: {exc}")
        return 1

    print("modelos instalados:", ", ".join(sorted(installed)))
    image_b64 = base64.b64encode(_png()).decode()

    for model in MODELS:
        if model not in installed:
            print(f"\n[{model}] NAO INSTALADO - pulando")
            continue
        print(f"\n=== {model} ===")

        status, data = post(
            "/api/chat",
            {
                "model": model,
                "messages": [{"role": "user", "content": "Responda apenas: OK"}],
                "stream": False,
                "options": {"num_predict": 32},
            },
        )
        text = data.get("message", {}).get("content", "") if status == 200 else ""
        print(f"  chat          : {status} {text.strip()[:50]!r}")

        status, data = post(
            "/api/chat",
            {
                "model": model,
                "messages": [
                    {"role": "user", "content": "WCAG 2.4.4 esta violado. Responda no schema."}
                ],
                "stream": False,
                "format": SCHEMA,
                "options": {"num_predict": 256},
            },
        )
        raw = data.get("message", {}).get("content", "") if status == 200 else ""
        parsed = "?"
        if status == 200:
            try:
                json.loads(raw)
                parsed = "JSON VALIDO"
            except json.JSONDecodeError:
                parsed = "JSON INVALIDO"
        print(f"  json_schema   : {status} {parsed}")

        status, data = post(
            "/api/chat",
            {
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": "Quais cores tem esta imagem 2x2?",
                        "images": [image_b64],
                    }
                ],
                "stream": False,
                "options": {"num_predict": 64},
            },
        )
        vision_text = data.get("message", {}).get("content", "") if status == 200 else ""
        print(f"  visao         : {status} {vision_text.strip()[:50]!r}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
