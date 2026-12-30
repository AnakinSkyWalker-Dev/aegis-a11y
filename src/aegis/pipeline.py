"""Pipeline: amarra configuracao, clientes, indice e agente.

Este modulo e o ponto unico de montagem. CLI, API, dashboard e servidor MCP
usam todos a mesma fabrica, entao nao existe divergencia entre "o que roda no
terminal" e "o que roda na API".
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from aegis.agent.graph import AuditGraph
from aegis.agent.nodes import AuditAgent
from aegis.collect.crawler import PageCollector, PageSnapshot
from aegis.config import Settings, get_settings
from aegis.llm.client import FakeLLM, LLMClient, build_client
from aegis.llm.embeddings import Embedder, build_embedder
from aegis.llm.rerank import Reranker, build_reranker
from aegis.logging import get_logger
from aegis.models import AuditReport
from aegis.rag.corpus import (
    build_default_corpus,
    corpus_stats,
    find_packaged_corpus,
    load_chunks,
    save_chunks,
)
from aegis.rag.index import HybridRetriever
from aegis.utils import normalize_url

log = get_logger(__name__)

CORPUS_FILENAME = "corpus.jsonl"
INDEX_DIRNAME = "index"


@dataclass(slots=True)
class Pipeline:
    """Pipeline de auditoria pronto para uso."""

    settings: Settings
    llm: LLMClient
    embedder: Embedder
    reranker: Reranker | None
    retriever: HybridRetriever
    agent: AuditAgent
    graph: AuditGraph
    offline: bool = False

    # ------------------------------------------------------------ montagem
    @classmethod
    def build(
        cls,
        settings: Settings | None = None,
        *,
        offline: bool = False,
        rebuild_corpus: bool = False,
    ) -> Pipeline:
        """Monta o pipeline completo.

        Em modo ``offline`` o LLM e substituido por um backend deterministico -
        usado nos testes e no gate de CI, onde nao ha credencial nem rede.
        """
        settings = settings or get_settings()
        settings.ensure_dirs()

        embedder = build_embedder(
            provider=settings.embedding_provider,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.embedding_model,
            dim=settings.embedding_dim,
            reranker_api_key=settings.reranker_api_key,
        )

        reranker: Reranker | None = None
        if settings.reranker_provider != "none":
            try:
                reranker = build_reranker(
                    provider=settings.reranker_provider,
                    api_key=settings.reranker_api_key or settings.llm_api_key,
                    model=settings.reranker_model,
                )
            except Exception as exc:
                log.warning("pipeline.reranker_unavailable", error=str(exc))
                reranker = None

        retriever = cls._load_or_build_retriever(
            settings,
            embedder=embedder,
            reranker=reranker,
            rebuild_corpus=rebuild_corpus,
        )

        if offline or settings.offline or not settings.has_live_llm():
            llm: LLMClient = FakeLLM()
            offline = True
            log.info("pipeline.offline_mode")
        else:
            llm = build_client(
                api_key=settings.llm_api_key,
                base_url=settings.llm_base_url,
                provider=settings.llm_provider,
                timeout=float(settings.llm_timeout),
                num_ctx=settings.llm_context_window,
                keep_alive=settings.llm_keep_alive,
                think=settings.llm_think,
                vision=settings.llm_vision,
            )
            log.info(
                "pipeline.llm_ready",
                provider=settings.llm_provider,
                model=settings.llm_model,
                base_url=settings.llm_base_url,
            )

        agent = AuditAgent(llm=llm, retriever=retriever, settings=settings)
        graph = AuditGraph(agent=agent)

        return cls(
            settings=settings,
            llm=llm,
            embedder=embedder,
            reranker=reranker,
            retriever=retriever,
            agent=agent,
            graph=graph,
            offline=offline,
        )

    @staticmethod
    def _load_or_build_retriever(
        settings: Settings,
        *,
        embedder: Embedder,
        reranker: Reranker | None,
        rebuild_corpus: bool,
    ) -> HybridRetriever:
        """Carrega o indice salvo; se nao existir, usa o corpus versionado.

        Ordem de precedencia:

        1. ``.aegis/corpus/corpus.jsonl`` - corpus construido localmente;
        2. ``corpus/corpus.jsonl`` (versionado no repo) ou o corpus empacotado
           no wheel - corpus canonico, permite rodar sem rede e sem rebuild;
        3. download das fontes da W3C - so quando nenhum dos dois existe.
        """
        corpus_path = settings.data_dir / "corpus" / CORPUS_FILENAME
        packaged_path = find_packaged_corpus()
        index_dir = settings.data_dir / INDEX_DIRNAME

        index_ready = (index_dir / "chunks.jsonl").exists()
        if corpus_path.exists() and index_ready and not rebuild_corpus:
            chunks = load_chunks(corpus_path)
            log.info("pipeline.corpus_loaded", n_chunks=len(chunks))
            return HybridRetriever.load(
                index_dir,
                embedder=embedder,
                reranker=reranker,
                top_k=6,
                chunks=chunks,
            )

        if corpus_path.exists() and not rebuild_corpus:
            # Corpus ja materializado: falta apenas (re)construir o indice.
            chunks = load_chunks(corpus_path)
            log.info("pipeline.corpus_loaded", n_chunks=len(chunks))
        elif packaged_path is not None and not rebuild_corpus:
            chunks = load_chunks(packaged_path)
            log.info(
                "pipeline.corpus_packaged",
                n_chunks=len(chunks),
                path=str(packaged_path),
            )
            save_chunks(chunks, corpus_path)
        else:
            log.info("pipeline.corpus_building")
            chunks = build_default_corpus()
            if not chunks:
                raise RuntimeError(
                    "Não foi possível montar o corpus normativo. "
                    "Verifique a conectividade com www.w3.org ou use um corpus local."
                )
            save_chunks(chunks, corpus_path)
            stats = corpus_stats(chunks)
            log.info("pipeline.corpus_built", **stats)

        retriever = HybridRetriever(chunks, embedder=embedder, reranker=reranker, top_k=6)
        retriever.save(index_dir)
        return retriever

    # ------------------------------------------------------------ auditoria
    def collector(self) -> PageCollector:
        """Cria um coletor com a configuracao corrente."""
        return PageCollector(
            user_agent=self.settings.user_agent,
            viewport=self.settings.viewport_size,
            timeout_ms=self.settings.crawl_timeout_ms,
            wait_until=self.settings.crawl_wait_until,
            artifacts_dir=self.settings.storage_path,
        )

    def capture(self, url: str) -> PageSnapshot:
        """Captura uma pagina."""
        return self.collector().capture_sync(normalize_url(url))

    def audit_snapshot(self, snapshot: PageSnapshot) -> AuditReport:
        """Executa a auditoria sobre um snapshot ja capturado."""
        return self.graph.run(snapshot)

    def audit_url(self, url: str) -> AuditReport:
        """Captura e audita uma URL."""
        snapshot = self.capture(url)
        return self.audit_snapshot(snapshot)

    def close(self) -> None:
        """Libera recursos (clientes HTTP)."""
        for closable in (self.llm, self.embedder, self.reranker):
            close = getattr(closable, "close", None)
            if callable(close):
                close()


def corpus_path(settings: Settings) -> Path:
    """Caminho do corpus salvo."""
    return settings.data_dir / "corpus" / CORPUS_FILENAME


def index_path(settings: Settings) -> Path:
    """Caminho do indice salvo."""
    return settings.data_dir / INDEX_DIRNAME
