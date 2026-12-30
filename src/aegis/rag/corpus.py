"""Construcao do corpus normativo do Aegis.

O corpus e montado a partir de fontes publicas e versionadas:

* **WCAG 2.2** (https://www.w3.org/TR/WCAG22/) - texto normativo de cada
  success criterion, com nivel de conformidade.
* **Understanding WCAG 2.2** (https://www.w3.org/WAI/WCAG22/Understanding/)
  - "In Brief", "Intent", "Benefits", "Examples" e "Test Rules" de cada SC.
  E aqui que mora o *como verificar*, que e o gargalo dos LLMs.
* **WCAG-EM** (https://www.w3.org/TR/wcag-em/) - metodologia de avaliacao,
  usada para instruir o agente sobre o que constitutes evidencia suficiente.
* **ARIA Authoring Practices** - regras de padrao para widgets ARIA.
* **Legislacao brasileira** - trechos curtos e citaveis, com referencia legal.

O corpus e materializado em JSONL versionado (``corpus/corpus.jsonl``), de modo
que a mesma avaliacao pode ser reproduzida meses depois sem depender da rede.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup, Tag

from aegis.config import PACKAGE_DIR, PROJECT_ROOT
from aegis.logging import get_logger
from aegis.models import ConformanceLevel, NormativeChunk
from aegis.utils import collapse_whitespace, sha256_hex, slugify, truncate

log = get_logger(__name__)

USER_AGENT = "aegis-a11y/0.1 (+https://github.com/AnakinSkyWalker-Dev/aegis-a11y)"

WCAG22_SPEC_URL = "https://www.w3.org/TR/WCAG22/"
WCAG22_UNDERSTANDING_URL = "https://www.w3.org/WAI/WCAG22/Understanding/{slug}.html"
WCAG_EM_URL = "https://www.w3.org/TR/wcag-em/"

_SECNO_RE = re.compile(r"Success Criterion\s+([0-9.]+)")


def find_packaged_corpus() -> Path | None:
    """Localiza o corpus versionado no repositorio ou empacotado no wheel."""
    for candidate in (
        PROJECT_ROOT / "corpus" / "corpus.jsonl",
        PACKAGE_DIR / "data" / "corpus.jsonl",
    ):
        if candidate.exists():
            return candidate
    return None


def make_soup(html: str) -> BeautifulSoup:
    """Cria um BeautifulSoup, preferindo lxml e degradando para html.parser."""
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:  # pragma: no cover - lxml ausente no ambiente
        return BeautifulSoup(html, "html.parser")


_LEVEL_RE = re.compile(r"\(Level\s+(A{1,3})\)")


@dataclass(slots=True)
class ScSpec:
    """Um success criterion extraido da especificacao."""

    sc_id: str
    title: str
    level: ConformanceLevel
    normative: str
    slug: str
    understanding_url: str

    @property
    def spec_url(self) -> str:
        """URL da secao na especificacao."""
        return f"{WCAG22_SPEC_URL}#{self.slug}"


@dataclass(slots=True)
class CorpusBuilder:
    """Monta o corpus normativo a partir das fontes publicas."""

    timeout: float = 60.0
    delay: float = 0.25
    include_understanding: bool = True
    include_brazilian_law: bool = True
    include_aria: bool = True
    include_wcag_em: bool = True
    _client: httpx.Client | None = field(default=None, init=False, repr=False)

    # ------------------------------------------------------------------ HTTP
    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=self.timeout,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            )
        return self._client

    def close(self) -> None:
        """Fecha o cliente HTTP."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def _get(self, url: str) -> str | None:
        """GET resiliente: devolve ``None`` em falha de rede (corpus pode ficar parcial)."""
        try:
            response = self._http().get(url)
            response.raise_for_status()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            log.warning("corpus.fetch_failed", url=url, error=str(exc))
            return None
        time.sleep(self.delay)
        return response.text

    # ------------------------------------------------------------- Parsing
    @staticmethod
    def parse_spec(html: str) -> list[ScSpec]:
        """Extrai os success criteria da pagina da especificacao."""
        soup = make_soup(html)
        specs: list[ScSpec] = []

        for section in soup.select("section.guideline"):
            heading = section.find("h4")
            if heading is None or not isinstance(heading, Tag):
                continue
            secno = heading.select_one(".secno")
            raw_number = (
                secno.get_text(" ", strip=True) if secno else heading.get_text(" ", strip=True)
            )
            match = _SECNO_RE.search(raw_number)
            if not match:
                continue

            sc_id = match.group(1).rstrip(".")
            title = collapse_whitespace(
                heading.get_text(" ", strip=True).replace(f"Success Criterion {sc_id}", "").strip()
            )
            title = re.sub(r"^Success Criterion\s+[0-9.]+\s*", "", title).strip()

            level_text = ""
            level_tag = section.select_one("p.conformance-level")
            if level_tag:
                level_text = level_tag.get_text(" ", strip=True)
            level_match = _LEVEL_RE.search(level_text)
            level = ConformanceLevel(level_match.group(1)) if level_match else ConformanceLevel.A

            normative_parts = [
                collapse_whitespace(p.get_text(" ", strip=True))
                for p in section.find_all("p", recursive=False)
            ]
            normative = " ".join(part for part in normative_parts if part)
            if not normative:
                continue

            raw_id = section.get("id")
            section_id = raw_id if isinstance(raw_id, str) else ""
            specs.append(
                ScSpec(
                    sc_id=sc_id,
                    title=title,
                    level=level,
                    normative=normative,
                    slug=section_id or slugify(title),
                    understanding_url=WCAG22_UNDERSTANDING_URL.format(slug=section_id),
                )
            )
        return specs

    @staticmethod
    def parse_understanding(html: str) -> dict[str, str]:
        """Extrai as secoes uteis de uma pagina Understanding."""
        soup = make_soup(html)
        sections: dict[str, str] = {}

        wanted = {"in brief": "brief", "intent": "intent", "benefits": "benefits"}

        for heading in soup.find_all(["h2", "h3"]):
            key = wanted.get(collapse_whitespace(heading.get_text(" ", strip=True)).lower())
            if not key:
                continue
            parts: list[str] = []
            for sibling in heading.find_next_siblings():
                if isinstance(sibling, Tag) and sibling.name in {"h2", "h3"}:
                    break
                text = collapse_whitespace(sibling.get_text(" ", strip=True))
                if text:
                    parts.append(text)
            if parts:
                sections[key] = " ".join(parts)

        # Test Rules referenciam as ACT rules - uteis para cruzar com ferramentas.
        rules: list[str] = []
        for link in soup.find_all("a", href=True):
            href = link["href"]
            if "act-rules" in href or "wcag-act" in href:
                label = collapse_whitespace(link.get_text(" ", strip=True))
                rules.append(f"{label} ({href})")
        if rules:
            sections["test_rules"] = " | ".join(dict.fromkeys(rules))

        # Techniques (Sufficient / Advisory / Failures) - ponte para a remediacao.
        techniques: list[str] = []
        for link in soup.find_all("a", href=True):
            href = link["href"]
            if "/Techniques/" in href or "/techniques/" in href:
                label = collapse_whitespace(link.get_text(" ", strip=True))
                if label:
                    techniques.append(f"{label} - {href}")
        if techniques:
            unique_techniques = list(dict.fromkeys(techniques))
            sections["techniques"] = " | ".join(unique_techniques[:25])

        return sections

    # ------------------------------------------------------------- Chunking
    @staticmethod
    def _chunk(spec: ScSpec, kind: str, text: str, order: int) -> NormativeChunk:
        """Cria um chunk do corpus a partir de um trecho."""
        text = collapse_whitespace(text)
        return NormativeChunk(
            id=f"wcag22-{spec.sc_id}-{kind}-{sha256_hex(spec.sc_id, kind, text)[:8]}",
            source="WCAG 2.2",
            sc_id=spec.sc_id,
            title=spec.title,
            level=spec.level,
            kind=kind,
            text=text,
            url=spec.spec_url if kind == "normative" else spec.understanding_url,
            order=order,
            metadata={"conformance_level": spec.level.value},
        )

    # -------------------------------------------------------------- Sources
    def build_wcag22(self) -> list[NormativeChunk]:
        """Constroi os chunks de WCAG 2.2 (normativo + understanding)."""
        chunks: list[NormativeChunk] = []
        html = self._get(WCAG22_SPEC_URL)
        if not html:
            log.warning("corpus.spec_unavailable")
            return chunks

        specs = self.parse_spec(html)
        log.info("corpus.spec_parsed", n_sc=len(specs))

        for index, spec in enumerate(specs):
            chunks.append(self._chunk(spec, "normative", spec.normative, index * 10))

            if not self.include_understanding:
                continue
            page = self._get(spec.understanding_url)
            if not page:
                continue
            sections = self.parse_understanding(page)
            for offset, (kind, label) in enumerate(
                [("intent", "Intent"), ("brief", "In Brief"), ("benefits", "Benefits")],
                start=1,
            ):
                body = sections.get(kind)
                if not body:
                    continue
                chunks.append(
                    self._chunk(
                        spec,
                        kind,
                        f"{label}: {body}",
                        index * 10 + offset,
                    )
                )
            if sections.get("test_rules"):
                chunks.append(
                    self._chunk(
                        spec,
                        "test_rules",
                        f"Test Rules (regras ACT correlatas): {sections['test_rules']}",
                        index * 10 + 4,
                    )
                )
        return chunks

    def build_wcag_em(self) -> list[NormativeChunk]:
        """Trechos de WCAG-EM: a metodologia que define o que e evidencia suficiente."""
        html = self._get(WCAG_EM_URL)
        if not html:
            return []
        soup = make_soup(html)
        chunks: list[NormativeChunk] = []
        order = 0
        for section in soup.select("section"):
            heading = section.find(["h2", "h3", "h4"])
            if heading is None:
                continue
            title = collapse_whitespace(heading.get_text(" ", strip=True))
            if not title or len(title) < 8:
                continue
            body_parts = [
                collapse_whitespace(p.get_text(" ", strip=True))
                for p in section.find_all("p", recursive=False)
            ]
            body = " ".join(part for part in body_parts if part)
            if len(body) < 120:
                continue
            chunks.append(
                NormativeChunk(
                    id=f"wcagem-{slugify(title)[:40]}-{order}",
                    source="WCAG-EM",
                    title=title,
                    kind="methodology",
                    text=truncate(body, 4000),
                    url=f"{WCAG_EM_URL}#{section.get('id')}" if section.get("id") else WCAG_EM_URL,
                    order=900_000 + order,
                )
            )
            order += 1
            if order >= 40:
                break
        return chunks

    def build_brazilian_law(self) -> list[NormativeChunk]:
        """Trechos de legislacao brasileira aplicavel a acessibilidade digital."""
        entries: list[tuple[str, str, str, str]] = [
            (
                "Lei 14.133/2021",
                "Art. 41 - Requisitos de habilitacao",
                "Acessibilidade como requisito de habilitacao em licitacoes publicas. "
                "A falta de atendimento pode implicar a desclassificacao do licitante, "
                "transformando acessibilidade em obrigacao comercial de altissimo valor. "
                "Texto: 'VI - acessibilidade para pessoas com deficiencia ou com "
                "mobilidade reduzida.'",
                "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14133.htm",
            ),
            (
                "Lei 13.146/2015 (LBI)",
                "Art. 63 - Acessibilidade de sítios eletronicos",
                "Obrigatoriedade de que os sitios eletronicos de orgaos publicos e de empresas "
                "privadas que prestem servicos sejam acessiveis a pessoas com deficiencia. "
                "Base legal do direito de exigir conformidade WCAG em contratos e licitacoes "
                "publicas brasileiras.",
                "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2015/lei/l13146.htm",
            ),
            (
                "Decreto 11.793/2023",
                "Regulamenta a Lei 13.146/2015 (LBI)",
                "Regulamenta a LBI e fixa diretrizes para a acessibilidade de conteudo "
                "eletronico e de atendimento nas organizacoes publicas e privadas.",
                "https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/decreto/d11793.htm",
            ),
            (
                "e-MAG 2.2",
                "Padrao de acessibilidade para sites governamentais",
                "O e-MAG 2.2 e o padrao brasileiro adotado para avaliacao de sites "
                "governamentais, alineado ao WCAG 2.0 AA. Contratacoes com o governo "
                "federal exigem declaracao de acessibilidade conforme a legislacao "
                "vigente (Lei 8.213/1991, art. 93).",
                "https://www.gov.br/pt-br/servicos/ferramentas-e-sistemas/emat",
            ),
            (
                "Lei 8.213/1991",
                "Art. 93 - Acessibilidade como requisito de habilitacao",
                "Exige que empresas com 100 ou mais empregados reservem de 2% a 5% dos "
                "cargos para beneficiarios reabilitados ou pessoas com deficiencia "
                "habilitadas, sob pena de multa em caso de descumprimento.",
                "https://www.planalto.gov.br/ccivil_03/leis/l8213cons.htm",
            ),
            (
                "LGPD (Lei 13.709/2018)",
                "Art. 46 - Medidas de seguranca e boas praticas",
                "Relevante para auditorias que coletam dados de pessoas com deficiencia em "
                "formularios: minimizacao, pseudonimizacao e registro de consentimento devem "
                "ser considerados no desenho da remediacao.",
                "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
            ),
        ]

        chunks: list[NormativeChunk] = []
        for order, (source, title, text, url) in enumerate(entries):
            chunks.append(
                NormativeChunk(
                    id=f"br-{slugify(source)[:30]}-{order}",
                    source=source,
                    title=title,
                    kind="legal",
                    text=collapse_whitespace(text),
                    url=url,
                    order=800_000 + order,
                    metadata={"jurisdiction": "BR"},
                )
            )
        return chunks

    def build_aria(self) -> list[NormativeChunk]:
        """Regras de padrao ARIA (APG) para os widgets mais usados."""
        # Cada entrada e (padrao do widget, regra de acessibilidade). O titulo e
        # a URL sao derivados do padrao (mesma convencao do resto do arquivo).
        entries: list[tuple[str, str]] = [
            (
                "button",
                "O nome acessivel de um botao deve descrever a acao executada. Botao apenas "
                "com icone precisa de texto alternativo ou aria-label descritivo; um rotulo "
                "generico como 'clique aqui' nao descreve a acao (WCAG 2.4.4 / 4.1.2).",
            ),
            (
                "link",
                "O texto do link deve ser suficiente para identificar o destino fora do "
                "contexto da pagina. Evite 'saiba mais', 'clique aqui' e 'leia mais' como "
                "texto unico de link (WCAG 2.4.4).",
            ),
            (
                "dialog",
                "Modais precisam de nome acessivel, foco preso dentro do dialogo enquanto "
                "aberto, e retorno do foco ao elemento que o abriu (WCAG 2.1.2 / 2.4.3).",
            ),
            (
                "textbox",
                "Todo campo de formulario precisa de rotulo programaticamente associado "
                "(label for, aria-label ou aria-labelledby). Placeholder nao e rotulo "
                "(WCAG 1.3.1 / 3.3.2 / 4.1.2).",
            ),
            (
                "combobox",
                "Listas de selecao precisam de nome acessivel e de papel explicito "
                "(role=combobox/listbox), com estado expandido anunciado (WCAG 4.1.2).",
            ),
            (
                "tabs",
                "A tab ativa precisa ter aria-selected=true e estar marcada como tab, e o "
                "conteudo precisa estar associado via aria-controls (WCAG 4.1.2).",
            ),
            (
                "checkbox",
                "Caixas de selecao precisam de nome acessivel e de estado marcado "
                "(aria-checked), incluindo o estado indeterminado (WCAG 4.1.2).",
            ),
            (
                "alert",
                "Mensagens de erro e mensagens de status devem ser perceptiveis por "
                "tecnologia assistiva sem mover o foco; use role=alert ou aria-live "
                "(WCAG 4.1.3).",
            ),
            (
                "landmark",
                "Use landmarks semanticos (header, nav, main, footer) para permitir "
                "navegacao por regio (WCAG 1.3.1 / 2.4.1).",
            ),
            (
                "table",
                "Tabelas de dados precisam de caption, th com escopo e cabecalhos "
                "associados (WCAG 1.3.1).",
            ),
        ]
        chunks: list[NormativeChunk] = []
        for order, (pattern, text) in enumerate(entries):
            chunks.append(
                NormativeChunk(
                    id=f"apg-{pattern}-{order}",
                    source="ARIA APG",
                    title=f"ARIA Authoring Practices - {pattern}",
                    kind="technique",
                    text=collapse_whitespace(text),
                    url=f"https://www.w3.org/WAI/ARIA/apg/patterns/{pattern}/",
                    order=700_000 + order,
                )
            )
        return chunks

    # -------------------------------------------------------------- Public
    def build(self) -> list[NormativeChunk]:
        """Monta o corpus completo."""
        chunks: list[NormativeChunk] = []
        chunks.extend(self.build_wcag22())
        if self.include_wcag_em:
            chunks.extend(self.build_wcag_em())
        if self.include_aria:
            chunks.extend(self.build_aria())
        if self.include_brazilian_law:
            chunks.extend(self.build_brazilian_law())
        log.info("corpus.built", n_chunks=len(chunks))
        return chunks


def build_default_corpus(
    *, include_understanding: bool = True, delay: float = 0.25
) -> list[NormativeChunk]:
    """Atalho para construir o corpus padrao."""
    builder = CorpusBuilder(include_understanding=include_understanding, delay=delay)
    try:
        return builder.build()
    finally:
        builder.close()


def save_chunks(chunks: Iterable[NormativeChunk], path: Path) -> Path:
    """Grava os chunks em JSONL."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for chunk in chunks:
            handle.write(chunk.model_dump_json() + "\n")
    return path


def load_chunks(path: Path) -> list[NormativeChunk]:
    """Le os chunks de um JSONL."""
    chunks: list[NormativeChunk] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                chunks.append(NormativeChunk.model_validate_json(line))
    return chunks


def corpus_stats(chunks: list[NormativeChunk]) -> dict[str, Any]:
    """Estatisticas do corpus, para o README e para o dashboard."""
    by_source: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    by_level: dict[str, int] = {}
    for chunk in chunks:
        by_source[chunk.source] = by_source.get(chunk.source, 0) + 1
        by_kind[chunk.kind] = by_kind.get(chunk.kind, 0) + 1
        level = chunk.level.value if chunk.level else "n/a"
        by_level[level] = by_level.get(level, 0) + 1
    return {
        "total": len(chunks),
        "by_source": by_source,
        "by_kind": by_kind,
        "by_level": by_level,
        "unique_sc": len({c.sc_id for c in chunks if c.sc_id}),
    }
