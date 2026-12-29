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
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import httpx
from pydantic import BaseModel

from aegis.llm.pricing import estimate_cost, price_known
from aegis.llm.schema import to_strict_schema
from aegis.logging import get_logger

log = get_logger(__name__)

_MAX_RETRIES = 5
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}

# O provider costuma dizer quanto tempo falta para a cota voltar.
_RETRY_HINT_RE = re.compile(r"try again in ([0-9]+(?:\.[0-9]+)?)\s*s", re.I)
_RETRY_DELAY_RE = re.compile(r'"retryDelay"\s*:\s*"([0-9]+(?:\.[0-9]+)?)s"', re.I)


def _retry_delay_hint(response: httpx.Response) -> float:
    """Extrai do provider o tempo de espera sugerido (0 se nao houver)."""
    header = response.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    text = response.text or ""
    match = _RETRY_HINT_RE.search(text) or _RETRY_DELAY_RE.search(text)
    if not match:
        return 0.0
    try:
        return float(match.group(1))
    except ValueError:  # pragma: no cover - formato inesperado
        return 0.0


class LLMRequestError(RuntimeError):
    """Falha de requisicao ao provider, com o status HTTP preservado.

    O status importa: um 400 costuma significar "este endpoint nao aceita
    este formato" (por exemplo, imagem em um modelo de texto), e nao
    "tente de novo". O agente usa essa informacao para degradar o pedido
    em vez de reprovar a auditoria inteira.

    O ``code`` do provider completa o quadro: ``json_validate_failed``
    significa "a geracao violou o schema que eu mesmo enviei", o que e
    diferente de "recusou o formato da requisicao" e merece outra
    degradacao (repetir sem os limites de tamanho).
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        model: str = "",
        code: str = "",
        failed_generation: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.model = model
        self.code = code
        # Texto que o provider recusou (quando ele devolve). E a unica forma
        # de medir o que o modelo realmente escreveu e dimensionar o limite
        # do schema com dado, em vez de palpite.
        self.failed_generation = failed_generation


def _error_body(response: httpx.Response) -> dict[str, Any]:
    """Le o corpo JSON da resposta do provider, se houver."""
    try:
        body = response.json()
    except Exception:  # pragma: no cover - corpo nao-JSON
        return {}
    return body if isinstance(body, dict) else {}


def _error_code(response: httpx.Response) -> str:
    """Extrai o ``error.code`` do corpo JSON da resposta do provider."""
    error = _error_body(response).get("error")
    if isinstance(error, dict):
        code = error.get("code")
        if isinstance(code, str):
            return code
    return ""


def _failed_generation(response: httpx.Response) -> str:
    """Extrai o texto recusado pelo provider (``failed_generation``)."""
    error = _error_body(response).get("error")
    if isinstance(error, dict):
        generation = error.get("failed_generation")
        if isinstance(generation, str):
            return generation
    return ""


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


def complete_with_relaxed_fallback(
    client: LLMClient,
    *,
    system: str,
    prompt: str,
    model: str,
    max_tokens: int,
    schema_model: type[BaseModel],
    json_name: str,
    temperature: float = 0.0,
    images: list[bytes] | None = None,
) -> LLMResponse:
    """Chama o provider e repete com mais folga se o schema for recusado.

    Alguns providers aplicam o ``maxLength`` do schema de forma **estrita** e
    rejeitam a geracao com HTTP 400 (``json_validate_failed``) quando o modelo
    passa alguns caracteres do limite. Reprovar a medicao por causa de um
    limite que o proprio cliente impoe seria medir o schema, nao o modelo.

    A repeticao **mantem** os limites, so que com folga dobrada: o schema sem
    limites deixaria o modelo escrever ate o teto de tokens e devolveria JSON
    truncado - trocar uma recusa por outra. Com folga, a geracao continua
    contida e o texto que vier e truncado na validacao do Pydantic.
    """
    relax_levels = (1.0, 2.0, 4.0)
    last_error: LLMRequestError | None = None
    for relax in relax_levels:
        try:
            return client.complete(
                system=system,
                prompt=prompt,
                model=model,
                images=images,
                temperature=temperature,
                max_tokens=max_tokens,
                json_schema=to_strict_schema(schema_model, bounded=True, relax=relax),
                json_name=json_name,
            )
        except LLMRequestError as exc:
            last_error = exc
            if exc.status_code != 400 or exc.code != "json_validate_failed":
                raise
            log.warning(
                "llm.schema_overflow",
                model=model,
                json_name=json_name,
                relax=relax,
                error=str(exc)[:200],
            )
    if last_error is not None:
        raise last_error
    raise RuntimeError("falha ao chamar o LLM mesmo com folga no schema")  # pragma: no cover


def _image_data_url(image: bytes, mime: str = "image/png") -> str:
    """Converte bytes de imagem em data URL."""
    return f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"


class _BaseRetryClient:
    """Logica compartilhada de retry com backoff exponencial."""

    timeout: float = 120.0
    max_retries: int = _MAX_RETRIES

    def _sleep_for(self, attempt: int) -> float:
        """Espera antes de repetir uma chamada que falhou por transporte."""
        wait = min(2**attempt * 0.5, 8.0)
        time.sleep(wait)
        return wait

    @staticmethod
    def _is_retryable(status: int) -> bool:
        return status in _RETRY_STATUS

    def _wait_for(self, attempt: int, response: httpx.Response | None = None) -> float:
        """Tempo de espera antes de repetir a chamada.

        Rate limit nao e "tente agora": o provider costuma dizer quanto tempo
        falta ("try again in 4.7s"). Ignorar esse aviso faz o cliente gastar
        as tentativas enquanto a cota ainda nao liberou - e a chamada morre
        por um limite que teria passado com alguns segundos de paciencia.
        """
        if response is None:
            return self._sleep_for(attempt)

        hint = _retry_delay_hint(response)
        base = 2**attempt * (5.0 if response.status_code == 429 else 0.5)
        wait = max(min(base, 30.0), min(hint, 60.0))
        time.sleep(wait)
        return wait


class OpenAICompatClient(_BaseRetryClient):
    """Cliente para qualquer endpoint compativel com a API OpenAI."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 120.0,
        vision: str = "auto",
    ) -> None:
        if not api_key:
            raise ValueError(
                "AEGIS_LLM_API_KEY vazio: configure uma chave ou use o backend offline."
            )
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.vision = vision
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def supports_vision(self, model: str) -> bool:
        """Compatível com a API OpenAI: presume suporte a imagem.

        Nao da para sondar a capacidade de um endpoint generico, entao o
        padrao (``auto``) e "assume que sim". Quando o provider recusa o
        formato com 400, o agente refaz a chamada sem imagem (degradacao
        honesta) e marca o modelo como somente-texto. ``off`` desliga a
        imagem sem tentar; ``on`` mantem o envio mesmo em caso de recusa.
        """
        return self.vision != "off"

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
                wait = self._wait_for(attempt, response)
                log.warning(
                    "llm.retry_status",
                    attempt=attempt,
                    status=response.status_code,
                    wait_s=round(wait, 1),
                    model=payload.get("model"),
                )
                continue

            raise LLMRequestError(
                f"LLM call failed ({response.status_code}) model={payload.get('model')}: "
                f"{response.text[:400]}",
                status_code=response.status_code,
                model=str(payload.get("model", "")),
                code=_error_code(response),
                failed_generation=_failed_generation(response),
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
        vision: str = "auto",
    ) -> None:
        if not api_key:
            raise ValueError("AEGIS_JUDGE_API_KEY vazio: o judge precisa de credencial.")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.vision = vision
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def supports_vision(self, model: str) -> bool:
        """A Anthropic aceita imagens nativas."""
        return self.vision != "off"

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
                self._wait_for(attempt, response)
                continue

            raise LLMRequestError(
                f"Judge call failed ({response.status_code}) model={payload.get('model')}: "
                f"{response.text[:400]}",
                status_code=response.status_code,
                model=str(payload.get("model", "")),
                code=_error_code(response),
                failed_generation=_failed_generation(response),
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
                wait = self._wait_for(attempt, response)
                log.warning(
                    "ollama.retry_status",
                    attempt=attempt,
                    status=response.status_code,
                    wait_s=round(wait, 1),
                    model=payload.get("model"),
                )
                continue

            raise LLMRequestError(
                f"Ollama call failed ({response.status_code}) model={payload.get('model')}: "
                f"{response.text[:400]}",
                status_code=response.status_code,
                model=str(payload.get("model", "")),
                code=_error_code(response),
                failed_generation=_failed_generation(response),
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
    """Gera um payload que respeita o schema, de forma deterministica.

    O schema e o do modelo Pydantic em modo estrito: models aninhados vem
    por ``$ref`` (com as definicoes em ``$defs``), campos opcionais usam
    ``anyOf`` com ``null``, e enums aparecem dentro da referencia. O
    sintetizador precisa resolver essas referencias — sem isso ele inventa
    valores que o proprio schema proibe (uma string no lugar de um objeto,
    um texto acima do ``maxLength``) e o **gate offline** passa a falhar por
    causa do backend, e nao do agente.
    """
    from aegis.utils import sha256_hex

    digest = sha256_hex(prompt)
    defs = schema.get("$defs")
    defs = defs if isinstance(defs, dict) else {}

    def build(node: Any, seed: str, depth: int = 0) -> Any:
        """Constroi um valor para o no do schema."""
        if not isinstance(node, dict) or depth > 8:
            return None

        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[-1]
            target = defs.get(name)
            if isinstance(target, dict):
                merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
                return build(merged, seed, depth + 1)

        alternatives = node.get("anyOf") or node.get("oneOf")
        if isinstance(alternatives, list):
            for option in alternatives:
                if isinstance(option, dict) and option.get("type") != "null":
                    return build(option, seed, depth + 1)
            return None

        node_type = node.get("type")
        if node_type == "object":
            obj: dict[str, Any] = {}
            for key, value in (node.get("properties") or {}).items():
                obj[key] = build(value, f"{seed}:{key}", depth + 1)
            return obj
        if node_type == "array":
            items = node.get("items") or {}
            count = max(1, min(int(node.get("minItems") or 1), 3))
            return [build(items, f"{seed}:{index}", depth + 1) for index in range(count)]
        if node_type == "boolean":
            return False
        if node_type == "integer":
            return int(digest[:4], 16) % 10
        if node_type == "number":
            return round((int(digest[:4], 16) % 1000) / 1000, 3)
        if node_type == "null":
            return None

        enum = node.get("enum")
        if isinstance(enum, list) and enum:
            return enum[int(digest[:2], 16) % len(enum)]
        if "const" in node:
            return node["const"]
        if "default" in node:
            return node["default"]

        text = f"offline-{seed.split(':')[-1]}"
        limit = node.get("maxLength")
        if isinstance(limit, int) and limit > 0:
            text = text[:limit]
        return text

    payload = build(schema, digest)
    return payload if isinstance(payload, dict) else {}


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
        return AnthropicClient(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            vision=vision,
        )
    if provider == "ollama":
        return OllamaClient(
            base_url=base_url,
            timeout=timeout,
            num_ctx=num_ctx,
            keep_alive=keep_alive,
            think=think,
            vision=vision,
        )
    return OpenAICompatClient(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        vision=vision,
    )
