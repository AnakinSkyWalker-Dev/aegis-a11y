"""Recuperacao hibrida sobre o corpus normativo.

Pipeline: **BM25 (lexical) + denso (semantico) -> fusao RRF -> reranking**.

O BM25 e implementado aqui, sem dependencia externa, para que a tokenizacao
(que precisa lidar com portugues: acentos, stopwords, numeros de criterio como
"2.4.4") fique explicita e testavel. A fusao por *Reciprocal Rank Fusion* evita
o problema de normalizar escores de origens diferentes - e o estado da arte
pratico para recuperacao hibrida.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from aegis.llm.embeddings import Embedder
from aegis.llm.rerank import Reranker
from aegis.logging import get_logger
from aegis.models import NormativeChunk, RetrievalHit
from aegis.utils import collapse_whitespace

log = get_logger(__name__)


def _chunks_fingerprint(chunks: list[NormativeChunk]) -> str:
    """Hash estavel do conteudo dos chunks (detecta corpus alterado)."""
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk.model_dump_json().encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", re.IGNORECASE)

# Stopwords portugues + ingleses comuns em textos normativos.
_STOPWORDS = frozenset(
    [
        "a",
        "as",
        "ao",
        "aos",
        "aquela",
        "aquelas",
        "aquele",
        "aqueles",
        "aquilo",
        "antes",
        "ainda",
        "apenas",
        "apos",
        "cada",
        "com",
        "como",
        "contra",
        "da",
        "das",
        "de",
        "dela",
        "dele",
        "deles",
        "depois",
        "desde",
        "deve",
        "devem",
        "donde",
        "dois",
        "e",
        "ela",
        "elas",
        "ele",
        "eles",
        "em",
        "entre",
        "era",
        "eram",
        "essa",
        "essas",
        "esse",
        "esses",
        "esta",
        "estas",
        "este",
        "estes",
        "estou",
        "foi",
        "foram",
        "ha",
        "isso",
        "isto",
        "ja",
        "lhe",
        "mais",
        "mas",
        "me",
        "mesmo",
        "meu",
        "meus",
        "minha",
        "minhas",
        "na",
        "nas",
        "nem",
        "no",
        "nos",
        "nossa",
        "nosso",
        "nossos",
        "num",
        "numa",
        "o",
        "os",
        "ou",
        "para",
        "pela",
        "pelas",
        "pelo",
        "pelos",
        "por",
        "qual",
        "quando",
        "que",
        "quem",
        "se",
        "sem",
        "seu",
        "seus",
        "sua",
        "suas",
        "tambem",
        "te",
        "tem",
        "tinha",
        "the",
        "of",
        "and",
        "to",
        "in",
        "is",
        "are",
        "for",
        "on",
        "with",
    ]
)

_CRITICAL_ID_RE = re.compile(r"\b(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\b")

# Versao da estrategia de indexacao. Quando muda, os embeddings salvos sao
# descartados: o indice gravado nao corresponde mais ao texto indexado.
INDEX_VERSION = 2


def index_text(chunk: NormativeChunk) -> str:
    """Texto usado para indexar um chunk (BM25 e embeddings).

    Inclui o **id do criterio** e o titulo. O texto normativo sozinho e curto
    demais ("(Level AA) Headings and labels describe topic or purpose.") e
    nao carrega o id: sem este prefixo, uma consulta com "2.4.6" nao casa
    com o chunk da WCAG 2.4.6 - foi exatamente o que zerou o recall de
    2.4.3, 2.4.6 e 3.1.1 na medicao de 2026-12-29.
    """
    parts: list[str] = []
    if chunk.sc_id:
        parts.append(chunk.sc_id)
    if chunk.title:
        parts.append(chunk.title)
    parts.append(chunk.text)
    return " ".join(parts)


def tokenize(text: str, *, keep_stopwords: bool = False) -> list[str]:
    """Tokeniza texto preservando identificadores de criterio (ex.: ``2.4.4``)."""
    tokens = _TOKEN_RE.findall(text.lower())
    if keep_stopwords:
        return tokens
    return [
        token for token in tokens if token not in _STOPWORDS and (len(token) > 1 or token.isdigit())
    ]


def extract_criterion_ids(text: str) -> list[str]:
    """Extrai ids de criterio de sucesso citados no texto (ex.: ``['2.4.4']``)."""
    seen: list[str] = []
    for match in _CRITICAL_ID_RE.findall(text):
        if match not in seen:
            seen.append(match)
    return seen


class Bm25Index:
    """Implementacao de Okapi BM25 sobre documentos tokenizados."""

    def __init__(self, corpus: list[list[str]], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.corpus_size = len(corpus)
        self.doc_len = np.array([len(doc) for doc in corpus], dtype=np.float64)
        self.avgdl = float(self.doc_len.mean()) if self.corpus_size else 0.0
        self.doc_freqs: list[Counter[str]] = [Counter(doc) for doc in corpus]
        self.idf: dict[str, float] = {}
        self._build_idf()

    def _build_idf(self) -> None:
        """Calcula o IDF com a variante Roberson-Sparck Jones (positiva)."""
        if not self.corpus_size:
            return
        document_frequency: Counter[str] = Counter()
        for freqs in self.doc_freqs:
            document_frequency.update(freqs.keys())
        for term, freq in document_frequency.items():
            idf = math.log(1 + (self.corpus_size - freq + 0.5) / (freq + 0.5))
            self.idf[term] = idf

    def scores(self, query_tokens: list[str]) -> np.ndarray:
        """Pontua todos os documentos para uma consulta."""
        scores = np.zeros(self.corpus_size, dtype=np.float64)
        if not self.corpus_size or not query_tokens:
            return scores
        for term in query_tokens:
            idf = self.idf.get(term)
            if idf is None:
                continue
            for index, freqs in enumerate(self.doc_freqs):
                freq = freqs.get(term, 0)
                if not freq:
                    continue
                denominator = freq + self.k1 * (
                    1 - self.b + self.b * self.doc_len[index] / (self.avgdl or 1.0)
                )
                scores[index] += idf * (freq * (self.k1 + 1)) / denominator
        return scores

    def top_k(self, query_tokens: list[str], k: int) -> list[tuple[int, float]]:
        """Top-k por score decrescente."""
        scores = self.scores(query_tokens)
        if scores.size == 0:
            return []
        k = min(k, scores.size)
        order = np.argsort(-scores)[:k]
        return [(int(index), float(scores[index])) for index in order]


class HybridRetriever:
    """Recuperador hibrido (BM25 + denso + reranking)."""

    def __init__(
        self,
        chunks: list[NormativeChunk],
        *,
        embedder: Embedder,
        reranker: Reranker | None = None,
        top_k: int = 6,
        candidate_multiplier: int = 5,
        rrf_k: int = 60,
        embeddings: np.ndarray | None = None,
    ) -> None:
        if not chunks:
            raise ValueError("O corpus nao pode estar vazio.")
        self.chunks = chunks
        self.embedder = embedder
        self.reranker = reranker
        self.top_k = top_k
        self.candidate_multiplier = candidate_multiplier
        self.rrf_k = rrf_k

        tokenized = [tokenize(index_text(chunk)) for chunk in chunks]
        self.bm25 = Bm25Index(tokenized)
        # Embeddings ja calculados (indice salvo) sao reaproveitados: re-embeder
        # o corpus inteiro a cada carga custa cota da API e minutos de espera.
        self._embeddings = embeddings if embeddings is not None else self._embed_chunks()
        log.info(
            "retriever.built",
            n_chunks=len(chunks),
            dim=int(self._embeddings.shape[1]) if self._embeddings.size else 0,
        )

    def _embed_chunks(self) -> np.ndarray:
        """Gera (e memoiza) a matriz de embeddings do corpus."""
        vectors = self.embedder.embed([index_text(chunk) for chunk in self.chunks])
        matrix = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0.0] = 1.0
        return matrix / norms

    # ------------------------------------------------------------------ Busca
    def _dense_scores(self, query: str) -> np.ndarray:
        """Score de similaridade de cosseno para todos os chunks."""
        vector = np.asarray(self.embedder.embed([query])[0], dtype=np.float32)
        norm = float(np.linalg.norm(vector))
        if norm == 0.0:
            return np.zeros(len(self.chunks), dtype=np.float32)
        scores: np.ndarray = self._embeddings @ (vector / norm)
        return scores

    def search(
        self,
        query: str,
        *,
        top_k: int | None = None,
        sc_filter: Iterable[str] | None = None,
        kinds: Iterable[str] | None = None,
    ) -> list[RetrievalHit]:
        """Busca hibrida com fusao RRF e reranking opcional."""
        limit = top_k or self.top_k
        candidates = max(limit * self.candidate_multiplier, limit)

        query_tokens = tokenize(query)
        bm25_hits = self.bm25.top_k(query_tokens, candidates)
        dense_scores = self._dense_scores(query)
        dense_order = np.argsort(-dense_scores)[:candidates]
        dense_hits = [(int(index), float(dense_scores[index])) for index in dense_order]

        allowed: set[str] | None = None
        if sc_filter is not None:
            allowed = {value.strip() for value in sc_filter if value.strip()}

        allowed_kinds: set[str] | None = None
        if kinds is not None:
            allowed_kinds = {value.strip() for value in kinds if value.strip()}

        def eligible(index: int) -> bool:
            chunk = self.chunks[index]
            if allowed is not None and (chunk.sc_id or "") not in allowed:
                return False
            return allowed_kinds is None or chunk.kind in allowed_kinds

        fused: dict[int, float] = {}
        bm25_rank: dict[int, int] = {}
        dense_rank: dict[int, int] = {}

        for rank, (index, _score) in enumerate(bm25_hits):
            if not eligible(index):
                continue
            fused[index] = fused.get(index, 0.0) + 1.0 / (self.rrf_k + rank + 1)
            bm25_rank[index] = rank
        for rank, (index, _score) in enumerate(dense_hits):
            if not eligible(index):
                continue
            fused[index] = fused.get(index, 0.0) + 1.0 / (self.rrf_k + rank + 1)
            dense_rank[index] = rank

        ordered = sorted(fused.items(), key=lambda pair: pair[1], reverse=True)[:candidates]
        if not ordered:
            return []

        hits = [
            RetrievalHit(
                chunk=self.chunks[index],
                score=round(score, 6),
                bm25_rank=bm25_rank.get(index),
                dense_rank=dense_rank.get(index),
            )
            for index, score in ordered
        ]

        if self.reranker is not None:
            hits = self._apply_reranker(query, hits, limit)

        return hits[:limit]

    def _apply_reranker(
        self, query: str, hits: list[RetrievalHit], limit: int
    ) -> list[RetrievalHit]:
        """Reordena os hits com o reranker, preservando o mapeamento de indices."""
        if not hits:
            return hits
        documents = [hit.chunk.text for hit in hits]
        reranker = self.reranker
        if reranker is None:
            return hits[:limit]
        try:
            ranked = reranker.rerank(query, documents, limit)
        except Exception as exc:  # pragma: no cover - falha de rede do reranker
            log.warning("rerank.error", error=str(exc))
            return hits[:limit]

        reranked: list[RetrievalHit] = []
        for position, (index, score) in enumerate(ranked):
            hit = hits[index].model_copy(
                update={"rerank_rank": position, "rerank_score": round(float(score), 6)}
            )
            reranked.append(hit)
        return reranked

    # ---------------------------------------------------------- Persistencia
    def save(self, directory: Path) -> Path:
        """Persiste o indice (chunks + embeddings) em disco."""
        directory.mkdir(parents=True, exist_ok=True)
        chunks_path = directory / "chunks.jsonl"
        with chunks_path.open("w", encoding="utf-8", newline="\n") as handle:
            for chunk in self.chunks:
                handle.write(chunk.model_dump_json() + "\n")
        np.save(directory / "embeddings.npy", self._embeddings)
        (directory / "meta.json").write_text(
            json.dumps(
                {
                    "n_chunks": len(self.chunks),
                    "dim": int(self._embeddings.shape[1]) if self._embeddings.size else 0,
                    "embedder": self.embedder.identity,
                    "chunks_hash": _chunks_fingerprint(self.chunks),
                    "top_k": self.top_k,
                    "version": INDEX_VERSION,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        log.info("retriever.saved", path=str(directory), n_chunks=len(self.chunks))
        return directory

    @classmethod
    def load(
        cls,
        directory: Path,
        *,
        embedder: Embedder,
        reranker: Reranker | None = None,
        top_k: int = 6,
        chunks: list[NormativeChunk] | None = None,
    ) -> HybridRetriever:
        """Recupera um indice salvo do disco.

        Quando ``chunks`` e fornecido (o corpus canonico atual), o indice
        gravado so e reaproveitado se o conteudo dos chunks bater com o que
        foi indexado - corpus editado/rebuildado invalida o indice.
        """
        if chunks is None:
            file_chunks: list[NormativeChunk] = []
            chunks_path = directory / "chunks.jsonl"
            with chunks_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        file_chunks.append(NormativeChunk.model_validate_json(line))
            chunks = file_chunks

        expected_hash = _chunks_fingerprint(chunks)
        matrix: np.ndarray | None = None
        matrix_path = directory / "embeddings.npy"
        meta_path = directory / "meta.json"
        stale_reason = ""
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                meta = {}
            if meta.get("version") != INDEX_VERSION:
                stale_reason = (
                    f"indice gravado com a estrategia v{meta.get('version')} "
                    f"(atual v{INDEX_VERSION})"
                )
            elif meta.get("embedder") != embedder.identity:
                # Mesma dimensao, embedder diferente: os vetores gravados e a
                # consulta vivem em espacos vetoriais distintos. Reaproveitar
                # seria comparar coisas sem sentido.
                stale_reason = (
                    f"embedder gravado {meta.get('embedder')} (atual {embedder.identity})"
                )
            elif meta.get("chunks_hash") != expected_hash:
                # O corpus mudou (ex.: `aegis corpus build --rebuild`) desde
                # que o indice foi gravado: chunks e embeddings estao velhos.
                stale_reason = "corpus mudou desde que o indice foi gravado"
        else:
            stale_reason = "meta.json ausente"

        if matrix_path.exists() and not stale_reason:
            candidate = np.load(matrix_path)
            if candidate.shape[0] != len(chunks):
                stale_reason = "numero de linhas diverge do corpus"
            elif candidate.shape[1] != embedder.dim:
                stale_reason = "dimensao diferente do embedder atual (provedor mudou?)"
            else:
                matrix = candidate
        elif stale_reason:
            log.warning(
                "retriever.embeddings_discarded",
                reason=stale_reason,
                n_chunks=len(chunks),
            )

        retriever = cls(
            chunks,
            embedder=embedder,
            reranker=reranker,
            top_k=top_k,
            embeddings=matrix,
        )
        if matrix is None:
            # O indice gravado nao servia: recalcula e persiste para nao
            # re-embeder o corpus a cada carga do pipeline.
            retriever.save(directory)
        return retriever


def build_query(question: str, *, hints: Iterable[str] = ()) -> str:
    """Monta a consulta de recuperacao a partir da pergunta e de dicas."""
    parts = [collapse_whitespace(question)]
    hint_list = [collapse_whitespace(hint) for hint in hints if hint and hint.strip()]
    if hint_list:
        parts.append(" ".join(hint_list))
    return " ".join(parts)
