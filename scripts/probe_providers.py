"""Sonda de provedores de LLM.

Verifica, em segundos, quais provedores estao de fato utilizaveis com as
credenciais configuradas - e com qual modelo. Util para o setup inicial e
para o troubleshooting de CI.

Uso::

    python scripts/probe_providers.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aegis.config import get_settings  # noqa: E402

JSON = {"Content-Type": "application/json"}


def _text(payload: dict[str, Any]) -> str:
    """Extrai o texto de uma resposta, qualquer que seja o formato."""
    if "choices" in payload:
        return str(payload["choices"][0]["message"]["content"])
    if "content" in payload:
        return "".join(block.get("text", "") for block in payload["content"])
    if "candidates" in payload:
        return str(payload["candidates"][0]["content"]["parts"][0]["text"])
    return ""


def probe(
    name: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
) -> tuple[bool, str]:
    """Executa uma chamada minima e devolve (ok, detalhe)."""
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=60.0)
    except httpx.HTTPError as exc:
        return False, f"erro de rede: {exc}"
    if response.status_code == 200:
        try:
            return True, _text(response.json()).strip()[:80]
        except (ValueError, KeyError, IndexError):
            return True, "resposta OK (formato inesperado)"
    return False, f"{response.status_code}: {response.text[:220]}"


def main() -> int:
    """Executa a sonda em todos os provedores."""
    if "--models" in sys.argv:
        return list_models()
    settings = get_settings()
    results: list[tuple[str, bool, str]] = []

    # --- Anthropic (sistema sob teste / judge) --------------------------
    anthropic_key = settings.judge_api_key
    for model in ("claude-sonnet-5-6", "claude-haiku-5-5", "claude-sonnet-4-6"):
        if not anthropic_key:
            break
        ok, detail = probe(
            f"anthropic/{model}",
            "https://api.anthropic.com/v1/messages",
            {
                "x-api-key": anthropic_key,
                "anthropic-version": "2023-06-01",
                **JSON,
            },
            {
                "model": model,
                "max_tokens": 16,
                "messages": [{"role": "user", "content": "responda apenas OK"}],
            },
        )
        results.append((f"anthropic/{model}", ok, detail))
        if ok:
            break

    # --- DeepSeek -------------------------------------------------------
    if settings.llm_api_key:
        ok, detail = probe(
            "deepseek/deepseek-chat",
            "https://api.deepseek.com/chat/completions",
            {"Authorization": f"Bearer {settings.llm_api_key}", **JSON},
            {
                "model": "deepseek-chat",
                "max_tokens": 16,
                "messages": [{"role": "user", "content": "responda apenas OK"}],
            },
        )
        results.append(("deepseek/deepseek-chat", ok, detail))

    # --- Gemini ----------------------------------------------------------
    gemini_key = _read_gemini_key()
    if gemini_key:
        for model in ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-3-flash"):
            ok, detail = probe(
                f"gemini/{model}",
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent?key={gemini_key}",
                JSON,
                {
                    "contents": [{"parts": [{"text": "responda apenas OK"}]}],
                    "generationConfig": {"maxOutputTokens": 16},
                },
            )
            results.append((f"gemini/{model}", ok, detail))
            if ok:
                break

    # --- Groq ------------------------------------------------------------
    groq_key = _read_groq_key()
    if groq_key:
        for model in ("llama-3.3-70b-versatile", "meta-llama/llama-4-scout-17b"):
            ok, detail = probe(
                f"groq/{model}",
                "https://api.groq.com/openai/v1/chat/completions",
                {"Authorization": f"Bearer {groq_key}", **JSON},
                {
                    "model": model,
                    "max_tokens": 16,
                    "messages": [{"role": "user", "content": "responda apenas OK"}],
                },
            )
            results.append((f"groq/{model}", ok, detail))
            if ok:
                break

    # --- Cohere (embeddings + rerank) ------------------------------------
    if settings.reranker_api_key:
        try:
            response = httpx.post(
                "https://api.cohere.com/v1/embed",
                headers={
                    "Authorization": f"Bearer {settings.reranker_api_key}",
                    **JSON,
                },
                json={
                    "texts": ["teste de acessibilidade"],
                    "model": settings.reranker_model.replace("rerank-", "embed-")
                    if "rerank" in settings.reranker_model
                    else "embed-multilingual-v3.0",
                    "input_type": "search_document",
                },
                timeout=60.0,
            )
            ok = response.status_code == 200
            detail = (
                f"dim={len(response.json()['embeddings'][0])}"
                if ok
                else f"{response.status_code}: {response.text[:180]}"
            )
            results.append((f"cohere/{settings.reranker_model}", ok, detail))
        except httpx.HTTPError as exc:
            results.append((f"cohere/{settings.reranker_model}", False, str(exc)))

    print("\n=== Provedores ===")
    for name, ok, detail in results:
        status = "OK   " if ok else "FALHA"
        print(f"[{status}] {name}: {detail}")

    working = [name for name, ok, _ in results if ok]
    print(f"\n{len(working)}/{len(results)} provedores disponiveis.")
    return 0 if working else 1


def _read_gemini_key() -> str:
    """Le a chave do Gemini do arquivo .env."""
    return _read_env_value("GEMINI_API_KEY")


def list_models() -> int:
    """Lista os modelos disponiveis em cada provedor."""
    groq_key = _read_groq_key()
    if groq_key:
        try:
            response = httpx.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {groq_key}"},
                timeout=60.0,
            )
            if response.status_code == 200:
                ids = sorted(model["id"] for model in response.json()["data"])
                print("GROQ:", ", ".join(ids))
            else:
                print(f"GROQ: {response.status_code} {response.text[:200]}")
        except httpx.HTTPError as exc:
            print(f"GROQ: erro {exc}")

    gemini_key = _read_gemini_key()
    if gemini_key:
        try:
            response = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models?key=" + gemini_key,
                timeout=60.0,
            )
            if response.status_code == 200:
                names = [
                    model["name"].replace("models/", "")
                    for model in response.json().get("models", [])
                    if "generateContent" in ",".join(model.get("supportedGenerationMethods", []))
                ]
                print("GEMINI:", ", ".join(sorted(names)))
            else:
                print(f"GEMINI: {response.status_code} {response.text[:200]}")
        except httpx.HTTPError as exc:
            print(f"GEMINI: erro {exc}")

    return 0


def _read_groq_key() -> str:
    """Le a chave do Groq do arquivo .env."""
    return _read_env_value("GROQ_API_KEY")


def _read_env_value(name: str) -> str:
    """Le um valor do .env do projeto."""
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip()
    return ""


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
