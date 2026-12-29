"""Camada de LLM: cliente agnostic, embeddings e reranking."""

from __future__ import annotations

from aegis.llm.client import (
    AnthropicClient,
    FakeLLM,
    LLMClient,
    LLMResponse,
    OpenAICompatClient,
    build_client,
)
from aegis.llm.embeddings import Embedder, HashEmbedder, build_embedder
from aegis.llm.rerank import Reranker, build_reranker

__all__ = [
    "AnthropicClient",
    "Embedder",
    "FakeLLM",
    "HashEmbedder",
    "LLMClient",
    "LLMResponse",
    "OpenAICompatClient",
    "Reranker",
    "build_client",
    "build_embedder",
    "build_reranker",
]
