"""Testes do indice de recuperacao hibrida."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from aegis.llm.embeddings import HashEmbedder
from aegis.llm.rerank import NoopReranker
from aegis.models import NormativeChunk
from aegis.rag.index import (
    INDEX_VERSION,
    Bm25Index,
    HybridRetriever,
    _chunks_fingerprint,
    extract_criterion_ids,
    tokenize,
)


def test_tokenize_remove_stopwords_em_portugues() -> None:
    tokens = tokenize("A imagem do link sobre a mesa de trabalho")
    assert "a" not in tokens
    assert "imagem" in tokens
    assert "trabalho" in tokens


def test_tokenize_preserva_identificador_de_criterio() -> None:
    tokens = tokenize("Verificar o criterio 2.4.4 do WCAG")
    assert "2.4.4" in tokens


def test_extract_criterion_ids() -> None:
    ids = extract_criterion_ids("Os criterios 2.4.4 e 1.1.1 foram violados; 2.4.4 de novo")
    assert ids == ["2.4.4", "1.1.1"]


def test_bm25_encontra_termo_relevante() -> None:
    corpus = [
        tokenize("o proposito de cada link pode ser determinado do texto do link"),
        tokenize("alternativas textuais para imagens que servem de informacao"),
        tokenize("foco visivel em todos os componentes da interface"),
    ]
    index = Bm25Index(corpus)
    hits = index.top_k(tokenize("link"), k=3)
    assert hits[0][0] == 0
    assert hits[0][1] > hits[1][1]


def test_hybrid_retriever_respeita_filtro_de_criterio(
    chunk_factory: Callable[..., NormativeChunk],
) -> None:
    chunks = [
        chunk_factory("c1", "2.4.4", text="proposito do link no contexto"),
        chunk_factory("c2", "1.1.1", text="texto alternativo para imagens"),
        chunk_factory("c3", "2.4.4", text="outro texto sobre link"),
    ]
    retriever = HybridRetriever(chunks, embedder=HashEmbedder(dim=128), reranker=None)
    hits = retriever.search("link", sc_filter=["2.4.4"])
    assert hits
    assert all(hit.chunk.sc_id == "2.4.4" for hit in hits)


def test_hybrid_retriever_usa_reranker(chunk_factory: Callable[..., NormativeChunk]) -> None:
    chunks = [
        chunk_factory("c1", "2.4.4", text="imagem sem texto alternativo"),
        chunk_factory("c2", "1.1.1", text="proposito do link"),
    ]
    retriever = HybridRetriever(
        chunks, embedder=HashEmbedder(dim=128), reranker=NoopReranker(), top_k=2
    )
    hits = retriever.search("link")
    assert hits[0].rerank_rank == 0
    assert hits[0].rerank_score is not None


def test_retriever_persiste_e_recupera(
    tmp_path: Path, chunk_factory: Callable[..., NormativeChunk]
) -> None:
    chunks = [chunk_factory("c1", "2.4.4"), chunk_factory("c2", "1.1.1")]
    retriever = HybridRetriever(chunks, embedder=HashEmbedder(dim=64), reranker=None)
    retriever.save(tmp_path)

    restored = HybridRetriever.load(tmp_path, embedder=HashEmbedder(dim=64), reranker=None)
    assert len(restored.chunks) == 2
    assert restored._embeddings.shape == (2, 64)
    assert np.allclose(restored._embeddings, retriever._embeddings)


def test_consulta_com_id_de_criterio_encontra_o_chunk(
    chunk_factory: Callable[..., NormativeChunk],
) -> None:
    """O id do criterio precisa ser recuperavel.

    O texto normativo da WCAG e curto e nao contem o id ("(Level AA)
    Headings and labels describe topic or purpose."). Sem indexar o id, uma
    consulta com "2.4.6" nao trazia o chunk da 2.4.6 - e o agente perdia
    esses criterios (recall zero na medicao de 2026-12-29).
    """
    chunks = [
        chunk_factory("c1", "2.4.6", text="(Level AA) Headings and labels describe topic."),
        chunk_factory("c2", "1.1.1", text="All non-text content has a text alternative."),
    ]
    retriever = HybridRetriever(chunks, embedder=HashEmbedder(dim=64), reranker=None)
    hits = retriever.search("2.4.6 cabecalho vazio", top_k=2)
    assert hits
    assert hits[0].chunk.sc_id == "2.4.6"


def test_indice_de_versao_descarte_desatualizado(
    tmp_path: Path, chunk_factory: Callable[..., NormativeChunk]
) -> None:
    """Um indice gravado com outra estrategia de indexacao e descartado."""
    import json

    chunks = [chunk_factory("c1", "2.4.4")]
    retriever = HybridRetriever(chunks, embedder=HashEmbedder(dim=64), reranker=None)
    retriever.save(tmp_path)

    meta_path = tmp_path / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["version"] = 0
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    restored = HybridRetriever.load(tmp_path, embedder=HashEmbedder(dim=64), reranker=None)
    assert restored.chunks[0].sc_id == "2.4.4"
    # O indice foi recalculado e persistido com a versao atual.
    new_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert new_meta["version"] == INDEX_VERSION


def test_indice_descarta_vetores_de_outro_embedder(
    tmp_path: Path, chunk_factory: Callable[..., NormativeChunk]
) -> None:
    """Embedder diferente com a mesma dimensao invalida o indice gravado.

    Dois embedders com a mesma dimensao produzem vetores em espacos
    diferentes: reaproveitar o corpus gravado com a consulta de outro
    provider nao e ruido, e mentira. O indice precisa ser refeito.
    """
    import json

    chunks = [chunk_factory("c1", "2.4.4")]
    retriever = HybridRetriever(chunks, embedder=HashEmbedder(dim=64), reranker=None)
    retriever.save(tmp_path)

    original = retriever._embeddings.copy()

    class _OutroEmbedder:
        dim = 64
        identity = "outro:modelo-x:64"

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[0.0] * 64 for _ in texts]

    restored = HybridRetriever.load(tmp_path, embedder=_OutroEmbedder(), reranker=None)

    # Os vetores gravados foram descartados e recalculados com o embedder atual.
    assert not np.allclose(restored._embeddings, original)
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert meta["embedder"] == "outro:modelo-x:64"


def test_indice_descarta_quando_o_corpus_muda(
    tmp_path: Path, chunk_factory: Callable[..., NormativeChunk]
) -> None:
    """Editar o corpus invalida o indice gravado (chunks e embeddings velhos)."""
    import json

    antigos = [chunk_factory("c1", "2.4.4", text="texto antigo do criterio")]
    retriever = HybridRetriever(antigos, embedder=HashEmbedder(dim=64), reranker=None)
    retriever.save(tmp_path)

    novos = [chunk_factory("c1", "2.4.4", text="texto corrigido do criterio")]
    restored = HybridRetriever.load(
        tmp_path,
        embedder=HashEmbedder(dim=64),
        reranker=None,
        chunks=novos,
    )
    assert restored.chunks[0].text == "texto corrigido do criterio"
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert meta["chunks_hash"] == _chunks_fingerprint(novos)
