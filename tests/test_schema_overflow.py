"""Recusa de schema do provider nao pode virar falha tecnica.

Regressao real, medida na rodagem hospedada: o provider (gpt-oss-20b) aplicou
o ``maxLength`` do schema de forma **estrita** e rejeitou a geracao com HTTP 400
``json_validate_failed`` porque o modelo escreveu 427 caracteres num campo de
400. O caso virou abstencao tecnica e saiu das metricas de qualidade - a
medicao mediava o nosso proprio limite de schema, nao o modelo.

Estes testes fixam as tres partes da correcao:

1. texto longo e truncado na validacao, em vez de reprovar a resposta;
2. o codigo de erro do provider e preservado (``LLMRequestError.code``);
3. a chamada e repetida **sem os limites de tamanho** quando o provider recusa
   a geracao por estouro do proprio schema.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from aegis.agent.schemas import VerificationVerdict
from aegis.llm.client import (
    LLMRequestError,
    LLMResponse,
    _error_code,
    complete_with_relaxed_fallback,
)


class _RecusaSchema:
    """Cliente que recusa a primeira geracao e devolve a segunda."""

    def __init__(self, *, status_code: int = 400, code: str = "json_validate_failed") -> None:
        self.status_code = status_code
        self.code = code
        self.schemas: list[dict[str, Any]] = []

    def supports_vision(self, model: str) -> bool:
        """Cliente de texto."""
        return False

    def complete(self, **kwargs: object) -> LLMResponse:
        """Recusa a primeira chamada; nas seguintes devolve uma resposta."""
        schema = kwargs.get("json_schema")
        self.schemas.append(schema if isinstance(schema, dict) else {})
        if len(self.schemas) == 1:
            raise LLMRequestError(
                "recusado",
                status_code=self.status_code,
                model=str(kwargs.get("model", "")),
                code=self.code,
            )
        return LLMResponse(text='{"reasoning": "ok"}', model=str(kwargs.get("model", "")))


def _max_len_of(schema: dict[str, Any], field: str) -> int | None:
    """Le o ``maxLength`` declarado para um campo do schema."""
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return None
    prop = properties.get(field)
    if not isinstance(prop, dict):
        return None
    limit = prop.get("maxLength")
    return limit if isinstance(limit, int) else None


def test_texto_longo_e_truncado_em_vez_de_reprovado() -> None:
    """Texto acima do limite e truncado, e o veredito continua valido."""
    verdict = VerificationVerdict(
        candidate_id="c1",
        verdict="confirmed",
        confidence=0.9,
        reasoning="x" * 900,
    )
    assert len(verdict.reasoning) == 600


def test_texto_dentro_do_limite_passa_intacto() -> None:
    """Texto dentro do limite nao e alterado."""
    verdict = VerificationVerdict(
        candidate_id="c1",
        verdict="refuted",
        confidence=0.2,
        reasoning="curto",
    )
    assert verdict.reasoning == "curto"


def test_codigo_de_erro_do_provider_e_preservado() -> None:
    """O codigo do provider (ex.: ``json_validate_failed``) fica na excecao."""
    response = httpx.Response(400, json={"error": {"code": "json_validate_failed"}})
    assert _error_code(response) == "json_validate_failed"


def test_codigo_ausente_nao_quebra() -> None:
    """Corpo sem codigo devolve string vazia, sem excecao."""
    response = httpx.Response(500, text="boom")
    assert _error_code(response) == ""


def test_repeticao_com_folga_apos_recusa_de_schema() -> None:
    """A segunda chamada dobra os limites - e nao os remove."""
    client = _RecusaSchema()
    response = complete_with_relaxed_fallback(
        client,  # type: ignore[arg-type]
        system="s",
        prompt="p",
        model="m",
        max_tokens=100,
        schema_model=VerificationVerdict,
        json_name="verification",
    )
    assert response.text
    assert _max_len_of(client.schemas[0], "reasoning") == 600
    assert _max_len_of(client.schemas[1], "reasoning") == 1201


def test_limites_continuam_presentes_na_repeticao() -> None:
    """A folga nao vira schema sem limites (o modelo escreveria ate o teto)."""
    client = _RecusaSchema()
    complete_with_relaxed_fallback(
        client,  # type: ignore[arg-type]
        system="s",
        prompt="p",
        model="m",
        max_tokens=100,
        schema_model=VerificationVerdict,
        json_name="verification",
    )
    assert "maxLength" in str(client.schemas[1])


def test_recusa_que_nao_e_de_schema_nao_e_repetida() -> None:
    """Um 500 comum sobe como falha tecnica, sem nova chamada."""
    client = _RecusaSchema(status_code=500, code="internal_server_error")
    with pytest.raises(LLMRequestError):
        complete_with_relaxed_fallback(
            client,  # type: ignore[arg-type]
            system="s",
            prompt="p",
            model="m",
            max_tokens=100,
            schema_model=VerificationVerdict,
            json_name="verification",
        )
    assert len(client.schemas) == 1


def test_agente_repete_sem_limites_quando_o_schema_e_recusado() -> None:
    """O agente degrada o schema e conclui a chamada em vez de reprovar."""
    from aegis.agent.nodes import AuditAgent
    from aegis.config import Settings
    from aegis.models import NormativeChunk
    from aegis.rag.index import HybridRetriever

    chunk = NormativeChunk(
        id="c1",
        source="WCAG 2.2",
        sc_id="1.1.1",
        title="Non-text Content",
        kind="normative",
        text="Todos os conteudos nao textuais tem alternativa textual.",
    )

    class _Embedder:
        dim = 8
        identity = "fake:8"

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[0.1] * 8 for _ in texts]

    client = _RecusaSchema()
    retriever = HybridRetriever([chunk], embedder=_Embedder(), reranker=None)
    agent = AuditAgent(
        llm=client,  # type: ignore[arg-type]
        retriever=retriever,
        settings=Settings(_env_file=None),
    )

    response, multimodal = agent._complete(
        system="s",
        prompt_for=lambda _multimodal: "p",
        model="m",
        images=[],
        schema_model=VerificationVerdict,
        json_name="verification",
        max_tokens=100,
    )
    assert response.text
    assert multimodal is False
    assert len(client.schemas) == 2
    assert _max_len_of(client.schemas[0], "reasoning") == 600
    assert _max_len_of(client.schemas[1], "reasoning") == 1201
