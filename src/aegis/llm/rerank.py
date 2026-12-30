"""Reranking de documentos recuperados.

O reranker e a etapa que separa "buscou palavras parecidas" de "entendeu a
pergunta". No Aegis ele reordena os candidatos da recuperacao hibrida antes
de o trecho normativo entrar no prompt do agente.

Backends: ``cohere`` (API), ``crossencoder`` (local, extra ``local``) e
``none`` (desliga o reranking, util para medir o ganho).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import httpx

from aegis.logging import get_logger

log = get_logger(__name__)


@runtime_checkable
class Reranker(Protocol):
    """Contrato de um reranker."""

    def rerank(self, query: str, documents: list[str], top_k: int) -> list[tuple[int, float]]:
        """Retorna ``(indice_original, score)`` ordenado por relevancia."""
        ...


class CohereReranker:
    """Reranker via API Cohere (``/v1/rerank``)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "rerank-multilingual-v3.0",
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("AEGIS_RERANKER_API_KEY vazio: reranker precisa de credencial.")
        self.api_key = api_key
        self.model = model
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        """Fecha o transporte HTTP."""
        self._client.close()

    def rerank(self, query: str, documents: list[str], top_k: int) -> list[tuple[int, float]]:
        """Reordena os documentos por relevancia."""
        if not documents:
            return []
        response = self._client.post(
            "https://api.cohere.com/v1/rerank",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "query": query,
                "documents": documents,
                "top_n": min(top_k, len(documents)),
            },
        )
        if response.status_code != 200:
            log.warning("rerank.failed", status=response.status_code)
            return [(index, 0.0) for index in range(min(top_k, len(documents)))]
        payload = response.json()
        results = payload.get("results", [])
        return [(int(item["index"]), float(item.get("relevance_score", 0.0))) for item in results]


class CrossEncoderReranker:
    """Reranker local com cross-encoder ONNX (extra ``local``).

    Usa o ONNX Runtime via ``fastembed``, que nao exige PyTorch nem GPU - o
    cross-encoder roda em CPU com latencia de dezenas de milissegundos.
    """

    def __init__(self, *, model: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - dependência opcional
            raise RuntimeError(
                "Backend crossencoder requer o extra 'local': pip install 'aegis-a11y[local]'"
            ) from exc
        self._model = TextCrossEncoder(model_name=model)

    def rerank(self, query: str, documents: list[str], top_k: int) -> list[tuple[int, float]]:
        """Reordena os documentos por relevancia (cross-encoder local)."""
        if not documents:
            return []
        results = self._model.rerank(query=query, documents=documents, top_n=top_k)
        return [(int(item["index"]), float(item["score"])) for item in results]


class NoopReranker:
    """Desliga o reranking (mantem a ordem da recuperacao)."""

    def rerank(self, query: str, documents: list[str], top_k: int) -> list[tuple[int, float]]:
        """Mantem a ordem original com score decrescente sintetico."""
        return [(index, 1.0 - index * 0.01) for index in range(min(top_k, len(documents)))]


def build_reranker(
    *,
    provider: str,
    api_key: str = "",
    model: str = "rerank-multilingual-v3.0",
) -> Reranker:
    """Fabrica o reranker conforme o provedor configurado.

    Provider hospedado **sem credencial** cai para o reranker inerte
    (``none``): a fusao RRF continua valendo, so que sem a reordenacao
    semantica do provider. E o mesmo tratamento que o embedder recebe.
    """
    if provider == "cohere":
        if not api_key:
            log.warning(
                "reranker.degraded",
                provider=provider,
                reason="sem credencial: fusao RRF sem reordenacao semantica",
            )
            return NoopReranker()
        return CohereReranker(api_key=api_key, model=model)
    if provider == "crossencoder":
        return CrossEncoderReranker(model=model)
    if provider == "none":
        return NoopReranker()
    raise ValueError(f"Provedor de reranker desconhecido: {provider!r}")
