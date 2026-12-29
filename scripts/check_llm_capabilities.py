"""Verifica as capacidades do LLM configurado.

Testa, contra o provedor ativo:

1. completion simples;
2. **structured output** (JSON Schema estrito) - recurso de que o agente
   depende para nunca inventar campo;
3. **visao** (imagem como data URL) - recurso de que o no de investigacao
   depende para ver a evidencia.

Uso::

    python scripts/check_llm_capabilities.py
"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aegis.config import Settings, get_settings  # noqa: E402
from aegis.llm.schema import to_strict_schema  # noqa: E402
from aegis.models import NormativeRef  # noqa: E402


def _tiny_png() -> bytes:
    """PNG 2x2 com quatro cores (usado para o teste de visao)."""
    from PIL import Image

    image = Image.new("RGB", (2, 2))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((1, 0), (0, 255, 0))
    image.putpixel((0, 1), (0, 0, 255))
    image.putpixel((1, 1), (255, 255, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def check(settings: Settings) -> int:
    """Executa as tres verificacoes e imprime o resultado."""
    from aegis.llm.client import OpenAICompatClient

    print(f"Provedor : {settings.llm_base_url}")
    print(f"Modelo   : {settings.llm_model}")
    print(f"Chave    : {'configurada' if settings.llm_api_key else 'AUSENTE'}")
    if not settings.llm_api_key:
        print("Sem credencial - nada a verificar.")
        return 1

    client = OpenAICompatClient(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout,
    )
    failures = 0

    # 1) completion simples
    try:
        response = client.complete(
            system="Responda de forma curta.",
            prompt="Responda apenas: OK",
            model=settings.llm_model,
            max_tokens=32,
        )
        print(f"[OK   ] completion -> {response.text.strip()[:60]!r}")
    except Exception as exc:
        print(f"[FALHA] completion -> {exc}")
        failures += 1

    # 2) structured output
    try:
        schema = to_strict_schema(NormativeRef)
        response = client.complete(
            system="Responda em JSON.",
            prompt="Monte uma referencia normativa WCAG 2.4.4.",
            model=settings.llm_model,
            max_tokens=256,
            json_schema=schema,
            json_name="normative_ref",
        )
        parsed = NormativeRef.model_validate(response.json())
        print(f"[OK   ] structured output -> {parsed.sc_id} / {parsed.title[:40]}")
    except Exception as exc:
        print(f"[FALHA] structured output -> {exc}")
        failures += 1

    # 3) visao
    try:
        data_url = "data:image/png;base64," + base64.b64encode(_tiny_png()).decode()
        http_response = httpx.post(
            f"{settings.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json={
                "model": settings.llm_model_investigate,
                "max_completion_tokens": 64,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "Quais cores tem esta imagem 2x2? Responda curto.",
                            },
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            },
            timeout=settings.llm_timeout,
        )
        if http_response.status_code == 200:
            text = http_response.json()["choices"][0]["message"]["content"]
            print(f"[OK   ] visao -> {text.strip()[:70]!r}")
        else:
            print(f"[FALHA] visao -> {http_response.status_code}: {http_response.text[:220]}")
            failures += 1
    except Exception as exc:
        print(f"[FALHA] visao -> {exc}")
        failures += 1

    client.close()
    return 0 if failures == 0 else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(check(get_settings()))
