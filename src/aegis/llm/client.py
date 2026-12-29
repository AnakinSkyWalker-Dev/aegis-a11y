"""Clientes de LLM.

O Aegis fala com **qualquer** endpoint compativel com a API OpenAI (OpenAI,
DeepSeek, Groq, Gemini no modo compativel, MiniMax, vLLM, LM Studio) e
tambem com a API da Anthropic - usada por padrao como *judge*, porque a
literatura recomenda usar um fornecedor diferente do sistema sob teste para
reduzir o vies de familia no LLM-as-a-judge.

O provider padrao e o **Ollama local** (``OllamaClient``): modelo rodando na
maquina do usuario, custo zero por token e nenhum dado da pagina auditada
sai da rede. Nenhuma chamada usa ``print``: tudo passa pelo logger
estruturado.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import httpx

from aegis.llm.pricing import estimate_cost, price_known
from aegis.logging import get_logger

log = get_logger(__name__)

_MAX_RETRIES = 3
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


@dataclass(slots=True)
class LLMResponse:
    """Resposta normalizada de uma chamada de LLM."""

    text: str
    model: str
    usage_in: int = 0
    usage_out: int = 0
    cost_usd: float = 0.0
    pricing_known: bool = True
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    def json(self) -> Any:
        """Interpreta a resposta como JSON (tolera cercas de markdown)."""
        text = self.text.strip()
        if text.startswith("```"):
            text = text.removeprefix("```json").removeprefix("```")
            text = text.removesuffix("```").strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                return json.loads(text[start : end + 1])
            raise


@runtime_checkable
class LLMClient(Protocol):
    """Contrato minimo de um cliente de LLM."""

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        images: list[bytes] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        json_name: str = "response",
    ) -> LLMResponse:
        """Executa uma completion. ``images`` sao PNG/JPEG em bytes."""
        ...

    def supports_vision(self, model: str) -> bool:
        """Informa se o modelo indicado aceita imagens.

        Modelos locais de texto nao aceitam imagens: enviar uma imagem para
        eles causa erro 400. O agente usa este metodo para degradar o prompt
        em vez de falhar.
        """
        ...


def _image_data_url(image: bytes, mime: str = "image/png") -> str:
    """Converte bytes de imagem em data URL."""
    return f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"


class _BaseRetryClient:
    """Logica compartilhada de retry com backoff exponencial."""

    timeout: float = 120.0
    max_retries: int = _MAX_RETRIES

    def _sleep_for(self, attempt: int) -> None:
        time.sleep(min(2**attempt * 0.5, 8.0))

    @staticmethod
    def _is_retryable(status: int) -> bool:
        return status in _RETRY_STATUS


class OpenAICompatClient(_BaseRetryClient):
    """Cliente para qualquer endpoint compativel com a API OpenAI."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 120.0,
    ) -> None:
        if not api_key:
            raise ValueError(
                "AEGIS_LLM_API_KEY vazio: configure uma chave ou use o backend offline."
            )
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def supports_vision(self, model: str) -> bool:
        """API compativel: presume suporte a imagem (configuravel por env)."""
        return True

    def __enter__(self) -> OpenAICompatClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        images: list[bytes] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        json_name: str = "response",
    ) -> LLMResponse:
        """Chama ``/chat/completions`` com retry e backoff."""
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for image in images or []:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": _image_data_url(image)},
                }
            )

        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "max_completion_tokens": max_tokens,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": json_name, "schema": json_schema, "strict": True},
            }

        started = time.perf_counter()
        data = self._post("/chat/completions", payload)
        elapsed = int((time.perf_counter() - started) * 1000)

        message = data["choices"][0]["message"]
        text = message.get("content") or ""
        usage = data.get("usage") or {}
        usage_in = int(usage.get("prompt_tokens") or 0)
        usage_out = int(usage.get("completion_tokens") or 0)
        cost = estimate_cost(model, usage_in, usage_out)

        log.debug(
            "llm.call",
            model=model,
            latency_ms=elapsed,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=cost,
        )
        return LLMResponse(
            text=text,
            model=model,
            usage_in=usage_in,
            usage_out=usage_out,
            cost_usd=cost,
            pricing_known=price_known(model),
            latency_ms=elapsed,
            raw=data,
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST com retry exponencial em erros transitorios."""
        url = f"{self.base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = self._client.post(url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                last_error = exc
                log.warning("llm.retry_transport", attempt=attempt, error=str(exc))
                self._sleep_for(attempt)
                continue

            if response.status_code == 200:
                result: dict[str, Any] = response.json()
                return result

            if self._is_retryable(response.status_code) and attempt < self.max_retries - 1:
                log.warning(
                    "llm.retry_status",
                    attempt=attempt,
                    status=response.status_code,
                    model=payload.get("model"),
                )
                self._sleep_for(attempt)
                continue

            raise RuntimeError(
                f"LLM call failed ({response.status_code}) model={payload.get('model')}: "
                f"{response.text[:400]}"
            )
        raise RuntimeError(f"LLM call failed after retries: {last_error}")


class AnthropicClient(_BaseRetryClient):
    """Cliente da API Anthropic (usado como judge de outro fornecedor)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 120.0,
    ) -> None:
        if not api_key:
            raise ValueError("AEGIS_JUDGE_API_KEY vazio: o judge precisa de credencial.")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def supports_vision(self, model: str) -> bool:
        """A Anthropic aceita imagens nativas."""
        return True

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        images: list[bytes] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        json_name: str = "response",
    ) -> LLMResponse:
        """Chama ``/v1/messages``.

        Para saida estruturada, a Anthropic recebe o schema via *tool* com
        ``tool_choice`` forcado - e o mecanismo nativo de structured output.
        """
        content: list[dict[str, Any]] = []
        if images:
            for image in images:
                content.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": base64.b64encode(image).decode("ascii"),
                        },
                    }
                )
        content.append({"type": "text", "text": prompt})

        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": content}],
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if json_schema is not None:
            payload["tools"] = [
                {
                    "name": json_name,
                    "description": "Retorne a resposta no schema estruturado.",
                    "input_schema": json_schema,
                }
            ]
            payload["tool_choice"] = {"type": "tool", "name": json_name}

        started = time.perf_counter()
        data = self._post("/v1/messages", payload)
        elapsed = int((time.perf_counter() - started) * 1000)

        text_parts: list[str] = []
        for block in data.get("content", []):
            if block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                text_parts.append(json.dumps(block.get("input", {}), ensure_ascii=False))
        text = "\n".join(part for part in text_parts if part)

        usage = data.get("usage") or {}
        usage_in = int(usage.get("input_tokens") or 0)
        usage_out = int(usage.get("output_tokens") or 0)
        cost = estimate_cost(model, usage_in, usage_out)

        log.debug(
            "llm.judge_call",
            model=model,
            latency_ms=elapsed,
            tokens_in=usage_in,
            tokens_out=usage_out,
        )
        return LLMResponse(
            text=text,
            model=model,
            usage_in=usage_in,
            usage_out=usage_out,
            cost_usd=cost,
            pricing_known=price_known(model),
            latency_ms=elapsed,
            raw=data,
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST com retry exponencial em erros transitorios."""
        url = f"{self.base_url}{path}"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = self._client.post(url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                last_error = exc
                log.warning("judge.retry_transport", attempt=attempt, error=str(exc))
                self._sleep_for(attempt)
                continue

            if response.status_code == 200:
                result: dict[str, Any] = response.json()
                return result

            if self._is_retryable(response.status_code) and attempt < self.max_retries - 1:
                self._sleep_for(attempt)
                continue

            raise RuntimeError(
                f"Judge call failed ({response.status_code}) model={payload.get('model')}: "
                f"{response.text[:400]}"
            )
        raise RuntimeError(f"Judge call failed after retries: {last_error}")


class OllamaClient(_BaseRetryClient):
    """Cliente nativo da API do Ollama (modelos locais).

    Usa ``/api/chat`` em vez do modo compativel com OpenAI porque o endpoint
    nativo expoe o que o pipeline local precisa:

    * ``format`` aceita o **schema JSON diretamente** (structured output sem
      tool-calling e sem validacao extra do lado do cliente);
    * ``options.num_ctx`` / ``options.num_predict`` controlam a janela e o
      limite de tokens - essential em CPU, onde cada token gerado e caro;
    * ``think: false`` desliga o modo de raciocinio dos modelos "thinking"
      (qwen3, glm), que em CPU multiplica o tempo por token;
    * ``messages[].images`` envia a imagem em base64 quando o modelo e
      multimodal.

    Custo por token: zero. Latencia: a do hardware.
    """

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:11434",
        timeout: float = 600.0,
        num_ctx: int = 8192,
        keep_alive: str = "30m",
        think: bool = False,
        vision: str = "auto",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.think = think
        self.vision = vision
        self._capabilities: dict[str, set[str]] = {}
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def supports_vision(self, model: str) -> bool:
        """Detecta suporte a imagem consultando o daemon.

        ``/api/show`` devolve as capacidades do modelo instalado
        (``completion``, ``tools``, ``thinking``, ``vision``). Sem isso, o
        agente tentaria anexar imagens a um modelo de texto e tomaria erro 400.
        """
        if self.vision == "off":
            return False
        if self.vision == "on":
            return True
        return "vision" in self.capabilities(model)

    def capabilities(self, model: str) -> set[str]:
        """Capacidades do modelo, cacheadas por modelo."""
        if model in self._capabilities:
            return self._capabilities[model]
        caps: set[str] = set()
        try:
            response = self._client.post(
                f"{self.base_url}/api/show", json={"name": model, "model": model}
            )
            if response.status_code == 200:
                caps = set(response.json().get("capabilities") or [])
            else:
                log.warning("ollama.capabilities_failed", model=model, status=response.status_code)
        except httpx.HTTPError as exc:
            log.warning("ollama.capabilities_error", model=model, error=str(exc))
        self._capabilities[model] = caps
        return caps

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        images: list[bytes] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        json_name: str = "response",
    ) -> LLMResponse:
        """Chama ``/api/chat`` com schema JSON e limite de tokens."""
        user_message: dict[str, Any] = {"role": "user", "content": prompt}
        if images:
            user_message["images"] = [base64.b64encode(image).decode("ascii") for image in images]

        options: dict[str, Any] = {"num_ctx": self.num_ctx, "num_predict": max_tokens}
        if temperature is not None:
            options["temperature"] = temperature

        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                user_message,
            ],
            "stream": False,
            "options": options,
            "keep_alive": self.keep_alive,
            "format": json_schema if json_schema is not None else "json",
        }
        if not self.think and "thinking" in self.capabilities(model):
            payload["think"] = False

        started = time.perf_counter()
        data = self._post("/api/chat", payload)
        elapsed = int((time.perf_counter() - started) * 1000)

        message = data.get("message") or {}
        text = message.get("content") or ""
        usage_in = int(data.get("prompt_eval_count") or 0)
        usage_out = int(data.get("eval_count") or 0)

        if not text.strip():
            raise RuntimeError(
                f"Ollama devolveu resposta vazia (model={model}, "
                f"tokens_out={usage_out}). Causas provaveis: o modelo consumiu "
                "todo o budget em raciocinio ou o schema esta incompativel."
            )

        log.debug(
            "llm.call",
            provider="ollama",
            model=model,
            latency_ms=elapsed,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=0.0,
        )
        return LLMResponse(
            text=text,
            model=model,
            usage_in=usage_in,
            usage_out=usage_out,
            cost_usd=0.0,
            pricing_known=True,
            latency_ms=elapsed,
            raw=data,
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST com retry exponencial em erros transitorios."""
        url = f"{self.base_url}{path}"
        headers = {"Content-Type": "application/json"}
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = self._client.post(url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                last_error = exc
                log.warning("ollama.retry_transport", attempt=attempt, error=str(exc))
                self._sleep_for(attempt)
                continue

            if response.status_code == 200:
                result: dict[str, Any] = response.json()
                return result

            if self._is_retryable(response.status_code) and attempt < self.max_retries - 1:
                log.warning(
                    "ollama.retry_status",
                    attempt=attempt,
                    status=response.status_code,
                    model=payload.get("model"),
                )
                self._sleep_for(attempt)
                continue

            raise RuntimeError(
                f"Ollama call failed ({response.status_code}) model={payload.get('model')}: "
                f"{response.text[:400]}"
            )
        raise RuntimeError(f"Ollama call failed after retries: {last_error}")


class FakeLLM:
    """Backend deterministico, sem rede.

    Usado em testes e no modo ``offline`` do harness de avaliacao: permite
    exercitar o grafo, os guardrails e o gate de CI sem gastar tokens e sem
    depender de credencial. As respostas sao derivadas do prompt de forma
    estavel (hash), para que o pipeline seja reprodutivel.
    """

    def __init__(self, *, seed: str = "aegis") -> None:
        self.seed = seed
        self.calls: list[dict[str, Any]] = []

    def close(self) -> None:
        """No-op (compatibilidade com a interface)."""

    def supports_vision(self, model: str) -> bool:
        """O backend deterministico nao processa imagens."""
        return False

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        images: list[bytes] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        json_name: str = "response",
    ) -> LLMResponse:
        """Produz uma resposta sintetica estavel."""
        self.calls.append({"system": system, "prompt": prompt, "model": model})
        payload: dict[str, Any] = {}
        if json_schema is not None:
            payload = _synthesize_payload(json_schema, prompt)
        text = json.dumps(payload, ensure_ascii=False) if payload else "[offline] sem schema"
        return LLMResponse(
            text=text,
            model=f"fake:{model}",
            usage_in=len(prompt) // 4,
            usage_out=len(text) // 4,
            cost_usd=0.0,
            pricing_known=True,
            latency_ms=1,
            raw={"offline": True},
        )


def _synthesize_payload(schema: dict[str, Any], prompt: str) -> dict[str, Any]:
    """Gera um payload que respeita o schema, de forma deterministica."""
    from aegis.utils import sha256_hex

    digest = sha256_hex(prompt)

    def build(node: dict[str, Any], seed: str) -> Any:
        node_type = node.get("type")
        if node_type == "object":
            obj: dict[str, Any] = {}
            for key, value in (node.get("properties") or {}).items():
                obj[key] = build(value, f"{seed}:{key}")
            return obj
        if node_type == "array":
            items = node.get("items") or {}
            return [build(items, seed)]
        if node_type == "boolean":
            return False
        if node_type == "integer":
            return int(digest[:4], 16) % 10
        if node_type == "number":
            return round((int(digest[:4], 16) % 1000) / 1000, 3)
        if node_type == "null":
            return None
        enum = node.get("enum")
        if enum:
            return enum[int(digest[:2], 16) % len(enum)]
        if "default" in node:
            return node["default"]
        return f"offline-{seed.split(':')[-1]}"

    payload: dict[str, Any] = build(schema, digest)
    return payload


def build_client(
    *,
    api_key: str,
    base_url: str,
    provider: str = "ollama",
    timeout: float = 600.0,
    num_ctx: int = 8192,
    keep_alive: str = "30m",
    think: bool = False,
    vision: str = "auto",
) -> LLMClient:
    """Fabrica o cliente conforme o provedor.

    ``ollama`` nao exige credencial: o daemon local e o provedor.
    """
    if provider == "anthropic":
        return AnthropicClient(api_key=api_key, base_url=base_url, timeout=timeout)
    if provider == "ollama":
        return OllamaClient(
            base_url=base_url,
            timeout=timeout,
            num_ctx=num_ctx,
            keep_alive=keep_alive,
            think=think,
            vision=vision,
        )
    return OpenAICompatClient(api_key=api_key, base_url=base_url, timeout=timeout)
