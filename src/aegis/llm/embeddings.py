"""Embeddings para a recuperacao hibrida.

Quatro backends, mesma interface:

* ``cohere``    - ``embed-multilingual-v3.0`` (padrao do projeto).
* ``openai``    - ``text-embedding-3-small`` (API compativel com OpenAI).
* ``fastembed`` - modelo local multilingue, sem GPU, sem custo (extra ``local``).
* ``hash``      - embedding deterministico sem dependencias, para testes offline.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from typing import Protocol, runtime_checkable

import httpx

from aegis.logging import get_logger

log = get_logger(__name__)

_TOKEN_RE = re.compile(r"[\wÀ-ÿ]+", re.UNICODE)

# Limite de textos por requisicao na API do Cohere (embed-multilingual-v3.0).
_COHERE_BATCH_SIZE = 96
# A conta trial devolve 429 acima de 100.000 tokens/minuto.
_COHERE_RETRY_STATUS = {429, 500, 502, 503, 504}
_COHERE_MAX_ATTEMPTS = 5


@runtime_checkable
class Embedder(Protocol):
    """Contrato de um provedor de embeddings."""

    @property
    def dim(self) -> int:
        """Dimensao do vetor produzido."""
        ...

    @property
    def identity(self) -> str:
        """Identidade do embedder: provedor, modelo e dimensao.

        E o que permite saber se um indice gravado pode ser reaproveitado.
        Dois provedores com a **mesma dimensao** produzem vetores em espacos
        vetoriais diferentes: comparar a consulta de um com o corpus do outro
        nao e ruido, e mentira.
        """
        ...

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Gera embeddings (vetores normalizados) para uma lista de textos."""
        ...


def _normalize(vector: list[float]) -> list[float]:
    """Normaliza um vetor para norma 1 (cosine similarity = dot product)."""
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return [value / norm for value in vector]


class OpenAIEmbedder:
    """Embeddings via API compativel com OpenAI (``/embeddings``)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "text-embedding-3-small",
        dim: int = 1536,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("AEGIS_LLM_API_KEY vazio: embeddings precisam de credencial.")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._dim = dim
        self._client = httpx.Client(timeout=timeout)

    @property
    def dim(self) -> int:
        """Dimensao do vetor."""
        return self._dim

    @property
    def identity(self) -> str:
        """Identidade do embedder (provedor, modelo e dimensao)."""
        return f"openai:{self.model}:{self._dim}"

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Gera embeddings em lote."""
        if not texts:
            return []
        response = self._client.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts, "dimensions": self._dim},
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"Embedding call failed ({response.status_code}): {response.text[:300]}"
            )
        payload = response.json()
        rows = sorted(payload["data"], key=lambda item: item.get("index", 0))
        vectors = [item["embedding"] for item in rows]
        if vectors:
            self._dim = len(vectors[0])
        return [_normalize(vector) for vector in vectors]


class FastEmbedEmbedder:
    """Embeddings locais via ONNX (extra ``local``). Sem GPU e sem custo."""

    def __init__(self, *, model: str = "intfloat/multilingual-e5-small", dim: int = 384) -> None:
        try:
            from fastembed import TextEmbedding  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - dependência opcional
            raise RuntimeError(
                "Backend fastembed requer o extra 'local': pip install 'aegis-a11y[local]'"
            ) from exc
        self._model = TextEmbedding(model_name=model)
        self._dim = dim
        self._model_name = model

    @property
    def dim(self) -> int:
        """Dimensao do vetor."""
        return self._dim

    @property
    def identity(self) -> str:
        """Identidade do embedder (provedor, modelo e dimensao)."""
        return f"fastembed:{self._model_name}:{self._dim}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Gera embeddings localmente."""
        if not texts:
            return []
        vectors = [list(map(float, vector)) for vector in self._model.embed(texts)]
        if vectors:
            self._dim = len(vectors[0])
        return [_normalize(vector) for vector in vectors]


class CohereEmbedder:
    """Embeddings via API Cohere (``/v1/embed``).

    O modelo ``embed-multilingual-v3.0`` e multilingue de verdade - o que
    importa para um corpus em portugues de partida.
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "embed-multilingual-v3.0",
        dim: int = 1024,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("AEGIS_RERANKER_API_KEY vazio: embeddings Cohere precisam de chave.")
        self.api_key = api_key
        self.model = model
        self._dim = dim
        self._client = httpx.Client(timeout=timeout)

    @property
    def dim(self) -> int:
        """Dimensao do vetor."""
        return self._dim

    @property
    def identity(self) -> str:
        """Identidade do embedder (provedor, modelo e dimensao)."""
        return f"cohere:{self.model}:{self._dim}"

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Gera embeddings em lote.

        A API do Cohere aceita no maximo 96 textos por requisicao, entao o
        corpus (461 chunks) e enviado em lotes - uma unica requisicao seria
        rejeitada com 400. A conta trial ainda impõe 100.000 tokens por
        minuto, o que devolve 429; nesse caso o lote e reenviado com espera
        crescente em vez de derrubar a execucao.
        """
        if not texts:
            return []
        batch_size = _COHERE_BATCH_SIZE
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            embeddings = self._embed_batch(batch)
            vectors.extend([[float(value) for value in vector] for vector in embeddings])
        if vectors:
            self._dim = len(vectors[0])
        return [_normalize(vector) for vector in vectors]

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        """Envia um lote ao Cohere, com retry em 429/5xx."""
        last_error = ""
        for attempt in range(_COHERE_MAX_ATTEMPTS):
            response = self._client.post(
                "https://api.cohere.com/v1/embed",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "texts": batch,
                    "model": self.model,
                    "input_type": "search_document",
                    "embedding_types": ["float"],
                },
            )
            if response.status_code == 200:
                payload = response.json()
                # A API devolve {"embeddings": {"float": [[...]]}} - o tipo vem
                # como chave, nao como lista direta.
                embeddings = payload.get("embeddings")
                if isinstance(embeddings, dict):
                    embeddings = embeddings.get("float", [])
                return [list(vector) for vector in embeddings or []]

            last_error = f"{response.status_code}: {response.text[:200]}"
            if response.status_code not in _COHERE_RETRY_STATUS:
                break
            wait = 5.0 * (2**attempt)
            log.warning(
                "cohere.embed_retry",
                attempt=attempt,
                status=response.status_code,
                wait_s=wait,
            )
            time.sleep(wait)
        raise RuntimeError(f"Embedding call failed: {last_error}")


class HashEmbedder:
    """Embedding deterministico baseado em hashing (sem dependencias).

    Nao e um modelo semantico - e um *placeholder* funcional que permite rodar
    o pipeline inteiro (e o CI) sem rede e sem chave. Serve para testes de
    integracao, nunca para producao.
    """

    def __init__(self, *, dim: int = 512) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        """Dimensao do vetor."""
        return self._dim

    @property
    def identity(self) -> str:
        """Identidade do embedder (provedor e dimensao)."""
        return f"hash:{self._dim}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Gera embeddings esparsos normalizados por hashing de tokens."""
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self._dim
            for token in _TOKEN_RE.findall(text.lower()):
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "big") % self._dim
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vector[index] += sign
            vectors.append(_normalize(vector))
        return vectors


def build_embedder(
    *,
    provider: str,
    api_key: str,
    base_url: str = "https://api.openai.com/v1",
    model: str = "",
    dim: int = 0,
    reranker_api_key: str = "",
) -> Embedder:
    """Fabrica o embedder conforme o provedor configurado.

    Provider hospedado **sem credencial** nao derruba o pipeline: o embedder
    cai para o deterministico (``hash``) e a recuperacao fica so com o
    BM25 - o mesmo tratamento que o reranker ja recebia. Sem isso, um
    ``.env`` com as variaveis em branco (o checklist do que existe)
    deixaria o Aegis nem sequer iniciar.
    """
    if provider == "openai":
        if not api_key:
            log.warning(
                "embedder.degraded",
                provider=provider,
                reason="sem credencial: recuperação densa indisponível",
            )
            return HashEmbedder(dim=dim or 512)
        return OpenAIEmbedder(
            api_key=api_key,
            base_url=base_url,
            model=model or "text-embedding-3-small",
            dim=dim or 1536,
        )
    if provider == "cohere":
        key = reranker_api_key or api_key
        if not key:
            log.warning(
                "embedder.degraded",
                provider=provider,
                reason="sem credencial: recuperação densa indisponível",
            )
            return HashEmbedder(dim=dim or 512)
        return CohereEmbedder(
            api_key=key,
            model=model or "embed-multilingual-v3.0",
            dim=dim or 1024,
        )
    if provider == "fastembed":
        # Modelos das outras opcoes nao existem no catalogo do fastembed:
        # cai no modelo local multilingue quando o valor veio do padrao.
        local_model = model
        if not local_model or local_model.startswith(("embed-", "text-embedding")):
            local_model = "intfloat/multilingual-e5-small"
        return FastEmbedEmbedder(model=local_model, dim=min(dim, 384) if dim else 384)
    if provider == "hash":
        return HashEmbedder(dim=dim or 512)
    raise ValueError(f"Provedor de embeddings desconhecido: {provider!r}")
