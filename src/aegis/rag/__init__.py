"""RAG: corpus normativo, indices e recuperacao."""

from __future__ import annotations

from aegis.rag.corpus import CorpusBuilder, build_default_corpus, load_chunks, save_chunks

__all__ = ["CorpusBuilder", "build_default_corpus", "load_chunks", "save_chunks"]
