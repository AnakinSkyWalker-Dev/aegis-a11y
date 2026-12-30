"""Testes deParsing do corpus normativo."""

from __future__ import annotations

from collections.abc import Callable

from aegis.models import NormativeChunk
from aegis.rag.corpus import CorpusBuilder, corpus_stats

SPEC_FIXTURE = """
<html><body>
<section id="link-purpose-in-context" class="guideline">
  <div class="header-wrapper">
    <h4 id="x2-4-4"><bdi class="secno">Success Criterion 2.4.4 </bdi>Link Purpose (In Context)</h4>
  </div>
  <p class="conformance-level">(Level A)</p>
  <p>The purpose of each link can be determined from the link text alone.</p>
</section>
<section id="non-text-content" class="guideline">
  <div class="header-wrapper">
    <h4 id="x1-1-1"><bdi class="secno">Success Criterion 1.1.1 </bdi>Non-text Content</h4>
  </div>
  <p class="conformance-level">(Level A)</p>
  <p>All non-text content has a text alternative that serves the equivalent purpose.</p>
</section>
<section id="contrast-minimum" class="guideline">
  <div class="header-wrapper">
    <h4 id="x1-4-3"><bdi class="secno">Success Criterion 1.4.3 </bdi>Contrast (Minimum)</h4>
  </div>
  <p class="conformance-level">(Level AA)</p>
  <p>The visual presentation of text has a contrast ratio of at least 4.5:1.</p>
</section>
</body></html>
"""


def test_parse_spec_extrai_criterios() -> None:
    specs = CorpusBuilder.parse_spec(SPEC_FIXTURE)
    assert len(specs) == 3
    ids = {spec.sc_id for spec in specs}
    assert ids == {"2.4.4", "1.1.1", "1.4.3"}


def test_parse_spec_extrai_nivel_e_texto() -> None:
    specs = {spec.sc_id: spec for spec in CorpusBuilder.parse_spec(SPEC_FIXTURE)}
    assert specs["1.4.3"].level.value == "AA"
    assert specs["2.4.4"].level.value == "A"
    assert "purpose of each link" in specs["2.4.4"].normative


def test_parse_spec_ignora_secoes_sem_criterio() -> None:
    specs = CorpusBuilder.parse_spec(
        '<section id="x" class="guideline"><h4>Introducao</h4><p>texto</p></section>'
    )
    assert specs == []


def test_corpus_stats_agrupa_por_fonte(chunk_factory: Callable[..., NormativeChunk]) -> None:
    chunks = [
        chunk_factory("c1", "2.4.4"),
        chunk_factory("c2", "1.1.1", kind="intent"),
    ]
    stats = corpus_stats(chunks)
    assert stats["total"] == 2
    assert stats["by_source"]["WCAG 2.2"] == 2
    assert stats["by_kind"]["intent"] == 1
    assert stats["unique_sc"] == 2
