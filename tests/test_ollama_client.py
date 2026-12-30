"""Testes do cliente Ollama (provider padrao do Aegis).

O cliente nativo e o caminho critico do modo local: ele envia o schema JSON
diretamente, controla o orcamento de tokens e **degrada sem visao** quando o
modelo instalado nao aceita imagem.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from aegis.llm.client import OllamaClient
from aegis.llm.schema import to_strict_schema


def _client(handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any) -> OllamaClient:
    """Cria um cliente com transporte simulado."""
    return OllamaClient(
        base_url="http://ollama.test", transport=httpx.MockTransport(handler), **kwargs
    )


def test_capacidades_detectam_visao_ausente() -> None:
    """Modelo sem 'vision' nao deve receber imagem."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200, json={"capabilities": ["completion", "tools", "thinking"], "model_info": {}}
        )

    client = _client(handler)
    assert client.supports_vision("qwen3:8b") is False
    assert "/api/show" in calls
    client.close()


def test_modo_de_visao_forcado() -> None:
    """'off' e 'on' ignoram a deteccao do daemon."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"capabilities": ["completion", "vision"]})

    off = _client(handler, vision="off")
    assert off.supports_vision("llava") is False
    off.close()

    on = _client(handler, vision="on")
    assert on.supports_vision("qwen3:8b") is True
    on.close()


def test_complete_envia_schema_e_limita_tokens() -> None:
    """O schema vai em 'format' e o limite de tokens em options."""
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": '{"violated": true}'},
                "prompt_eval_count": 120,
                "eval_count": 30,
                "total_duration": 2_000_000_000,
            },
        )

    client = _client(handler, num_ctx=4096, keep_alive="10m")
    schema = {"type": "object", "properties": {"violated": {"type": "boolean"}}}
    response = client.complete(
        system="system",
        prompt="prompt",
        model="qwen3:8b",
        max_tokens=256,
        json_schema=schema,
    )

    payload = seen["payload"]
    assert isinstance(payload, dict)
    assert payload["format"] == schema
    options = payload["options"]
    assert isinstance(options, dict)
    assert options["num_predict"] == 256
    assert options["num_ctx"] == 4096
    assert payload["keep_alive"] == "10m"
    assert response.usage_in == 120
    assert response.usage_out == 30
    assert response.cost_usd == 0.0
    client.close()


def test_mensagem_sem_imagem_nao_carrega_o_campo() -> None:
    """Modelo de texto nao deve receber 'images'."""
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"content": "{}"}, "eval_count": 1})

    client = _client(handler)
    client.complete(system="s", prompt="p", model="qwen3:8b")
    payload = seen["payload"]
    assert isinstance(payload, dict)
    messages = payload["messages"]
    assert isinstance(messages, list)
    assert "images" not in messages[-1]
    client.close()


def test_resposta_vazia_vira_erro_explicito() -> None:
    """Resposta vazia e erro - o no registra a abstencao com o motivo."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": ""}, "eval_count": 200})

    client = _client(handler)
    with pytest.raises(RuntimeError, match="resposta vazia"):
        client.complete(system="s", prompt="p", model="qwen3:8b")
    client.close()


def test_think_desligado_apenas_em_modelo_com_thinking() -> None:
    """'think: false' so vai para modelos que anunciam 'thinking'."""
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "thinking"]})
        return httpx.Response(200, json={"message": {"content": "{}"}, "eval_count": 1})

    client = _client(handler, think=False)
    client.complete(system="s", prompt="p", model="qwen3:8b")
    assert payloads[-1]["think"] is False
    client.close()

    payloads.clear()

    def handler_plain(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(200, json={"message": {"content": "{}"}, "eval_count": 1})

    client = _client(handler_plain, think=False)
    client.complete(system="s", prompt="p", model="llama3.1:latest")
    assert "think" not in payloads[-1]
    client.close()


def test_schema_delimitado_limita_a_geracao() -> None:
    """O schema estrito carrega maxLength: e o que segura a latencia local."""
    from aegis.agent.schemas import InvestigationVerdict

    schema = to_strict_schema(InvestigationVerdict, bounded=True)
    assert "maxLength" in json.dumps(schema)

    unbounded = to_strict_schema(InvestigationVerdict, bounded=False)
    assert "maxLength" not in json.dumps(unbounded)
    assert unbounded["additionalProperties"] is False
