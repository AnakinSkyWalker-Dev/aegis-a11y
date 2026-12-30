"""Sem credencial, o pipeline degrada - ele nao quebra.

Regressao real: com o ``.env`` com todas as variaveis em branco (o checklist
do que existe), o pipeline **nao subia**: ``CohereEmbedder`` lancava
``ValueError`` por falta de chave e o Aegis nem comecava a auditoria.

Agora o embedder hospedado sem credencial cai para o deterministico e o
reranker cai para o inerte: a recuperacao continua funcionando (BM25 + denso
com o indice ja gravado) e a degradacao fica registrada no log.
"""

from __future__ import annotations

from aegis.llm.embeddings import build_embedder
from aegis.llm.rerank import build_reranker


def test_embedder_sem_credencial_degrada_em_vez_de_quebrar() -> None:
    """Provedor hospedado sem chave nao pode derrubar o pipeline."""
    embedder = build_embedder(provider="cohere", api_key="", reranker_api_key="")
    assert embedder.dim > 0
    vectors = embedder.embed(["um texto qualquer", "outro texto"])
    assert len(vectors) == 2
    assert all(len(vector) == embedder.dim for vector in vectors)


def test_embedder_com_credencial_usa_o_provider_configurado() -> None:
    """Com chave, o embedder do provider e o que roda."""
    embedder = build_embedder(provider="cohere", api_key="chave-ficticia")
    assert embedder.__class__.__name__ == "CohereEmbedder"


def test_reranker_sem_credencial_degrada_em_vez_de_quebrar() -> None:
    """O reranker hospedado sem chave cai para o inerte."""
    reranker = build_reranker(provider="cohere", api_key="")
    assert reranker.__class__.__name__ == "NoopReranker"


def test_reranker_com_credencial_usa_o_provider_configurado() -> None:
    """Com chave, o reranker do provider e o que roda."""
    reranker = build_reranker(provider="cohere", api_key="chave-ficticia")
    assert reranker.__class__.__name__ == "CohereReranker"
