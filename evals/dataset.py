"""Gerador do conjunto golden sintetico.

O ground truth aqui e **por construcao**: o gerador parte de paginas
validas e injeta violacoes conhecidas. Isso elimina o vies de anotacao
humana - o principal limite de datasets de acessibilidade - e torna o
conjunto reproduzivel e versionavel.

Cada caso declara:
* o HTML resultante (``page_html``),
* os criterios WCAG esperados (``expected_sc_ids``),
* as violacoes injetadas (``injected``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aegis.models import EvalCase

BASE_STYLES = """
<style>
  * { box-sizing: border-box; }
  body { font-family: system-ui, sans-serif; margin: 0; color: #1a1a1a; background: #fff; }
  header { background: #0b3d2e; color: #fff; padding: 16px 24px; }
  nav a { color: #fff; margin-right: 16px; }
  main { padding: 24px; max-width: 960px; }
  .hero { background: #eef5f1; padding: 32px; border-radius: 12px; }
  .cta { display: inline-block; background: #0b3d2e; color: #fff; padding: 12px 20px;
         border-radius: 8px; text-decoration: none; }
  form { display: grid; gap: 12px; max-width: 480px; }
  label { font-weight: 600; }
  input, textarea, select { padding: 10px; border: 1px solid #999; border-radius: 6px; width: 100%; }
  button { background: #0b3d2e; color: #fff; border: 0; padding: 12px 20px; border-radius: 8px; }
  footer { padding: 24px; color: #555; border-top: 1px solid #ddd; margin-top: 32px; }
  .hero img { width: 100%; max-width: 420px; border-radius: 8px; }
</style>
"""

CLEAN_LANDING = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Estúdio Aurora - Marketing digital</title>
{styles}
</head>
<body>
<header>
  <nav aria-label="Navegação principal">
    <a href="/">Início</a>
    <a href="/servicos">Serviços</a>
    <a href="/sobre">Sobre nós</a>
    <a href="/contato">Contato</a>
  </nav>
</header>
<main>
  <section class="hero">
    <h1>Marketing digital que converte</h1>
    <p>Somos uma agencia digital brasileira focada em resultados.</p>
    <img src="/hero.jpg" alt="Equipe reunida em volta de uma mesa de trabalho">
    <a class="cta" href="/contato">Solicitar orçamento</a>
  </section>
  <section>
    <h2>O que fazemos</h2>
    <p>Criamos sites, redes sociais e campanhas de marketing.</p>
    <h3>Sites institucionais</h3>
    <p>Landing pages rápidas e acessíveis.</p>
  </section>
  <section>
    <h2>Fale com a gente</h2>
    <form action="/contato" method="post">
      <label for="nome">Nome</label>
      <input id="nome" name="nome" type="text">
      <label for="email">E-mail</label>
      <input id="email" name="email" type="email">
      <label for="mensagem">Mensagem</label>
      <textarea id="mensagem" name="mensagem" rows="4"></textarea>
      <button type="submit">Enviar mensagem</button>
    </form>
  </section>
</main>
<footer>
  <p>Estúdio Aurora - CNPJ 00.000.000/0001-00</p>
</footer>
</body>
</html>
"""

CLEAN_ARTICLE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Como escolher um fornecedor de acessibilidade</title>
{styles}
</head>
<body>
<header>
  <nav aria-label="Navegação principal">
    <a href="/">Início</a>
    <a href="/blog">Blog</a>
  </nav>
</header>
<main>
  <article>
    <h1>Como escolher um fornecedor de acessibilidade</h1>
    <p>Publicação revisada em dezembro de 2026.</p>
    <h2>O que verificar</h2>
    <p>Peça exemplos de auditorias com evidência.</p>
    <h3>Checklist</h3>
    <ul>
      <li>Relatório com evidência por achado</li>
      <li>Métricas de precisão e recall</li>
      <li>Política de Privacidade sobre dados coletados</li>
    </ul>
    <h2>Referências</h2>
    <p>Veja a <a href="/wcag">documentação do WCAG 2.2</a>.</p>
  </article>
</main>
<footer><p>Estúdio Aurora</p></footer>
</body>
</html>
"""


@dataclass(slots=True)
class Injection:
    """Uma violacao a ser injetada no HTML base."""

    name: str
    sc_ids: list[str]
    old: str
    new: str


INJECTIONS: list[Injection] = [
    Injection(
        name="img_missing_alt",
        sc_ids=["1.1.1"],
        old='<img src="/hero.jpg" alt="Equipe reunida em volta de uma mesa de trabalho">',
        new='<img src="/hero.jpg">',
    ),
    Injection(
        name="img_generic_alt",
        sc_ids=["1.1.1"],
        old='alt="Equipe reunida em volta de uma mesa de trabalho"',
        new='alt="imagem"',
    ),
    Injection(
        name="img_filename_alt",
        sc_ids=["1.1.1"],
        old='alt="Equipe reunida em volta de uma mesa de trabalho"',
        new='alt="hero.jpg"',
    ),
    Injection(
        name="link_generic_purpose",
        sc_ids=["2.4.4"],
        old='<a class="cta" href="/contato">Solicitar orçamento</a>',
        new='<a class="cta" href="/contato">Clique aqui</a>',
    ),
    Injection(
        name="link_generic_more",
        sc_ids=["2.4.4"],
        old='<a href="/sobre">Sobre nós</a>',
        new='<a href="/sobre">saiba mais</a>',
    ),
    Injection(
        name="link_empty_text",
        sc_ids=["2.4.4", "4.1.2"],
        old='<a href="/sobre">Sobre nós</a>',
        new='<a href="/sobre"><img src="/i.svg" alt=""></a>',
    ),
    Injection(
        name="input_missing_label",
        sc_ids=["3.3.2", "1.3.1", "4.1.2"],
        old="""<label for="email">E-mail</label>
      <input id="email" name="email" type="email">""",
        new='<input name="email" type="email" placeholder="seu@email.com.br">',
    ),
    Injection(
        name="input_placeholder_only",
        sc_ids=["3.3.2"],
        old="""<label for="nome">Nome</label>
      <input id="nome" name="nome" type="text">""",
        new='<input name="nome" type="text" placeholder="Nome completo">',
    ),
    Injection(
        name="button_empty_name",
        sc_ids=["4.1.2"],
        old='<button type="submit">Enviar mensagem</button>',
        new='<button type="submit"></button>',
    ),
    Injection(
        name="heading_skip",
        sc_ids=["1.3.1", "2.4.6"],
        old="<h3>Sites institucionais</h3>",
        new="<h4>Sites institucionais</h4>",
    ),
    Injection(
        name="heading_empty",
        sc_ids=["2.4.6"],
        old="<h2>O que fazemos</h2>",
        new="<h2></h2>",
    ),
    Injection(
        name="duplicate_id",
        # WCAG 2.2 removeu 4.1.1 (Parsing). Com id duplicado, o rotulo
        # "for=email" fica ambiguo e o nome acessivel do campo se perde:
        # o criterio vigente e 4.1.2 (Name, Role, Value).
        sc_ids=["4.1.2"],
        old='<label for="email">E-mail</label>\n      <input id="email" name="email" type="email">',
        new='<label for="email">E-mail</label>\n      <input id="email" name="email" type="email">\n'
        '      <input id="email" name="email2" type="email" aria-label="E-mail alternativo">',
    ),
    Injection(
        name="missing_document_lang",
        sc_ids=["3.1.1"],
        old='<html lang="pt-BR">',
        new="<html>",
    ),
    Injection(
        name="aria_hidden_focusable",
        sc_ids=["4.1.2", "2.4.3"],
        old='<a href="/contato">Contato</a>',
        new='<a href="/contato" aria-hidden="true">Contato</a>',
    ),
    Injection(
        name="positive_tabindex",
        sc_ids=["2.4.3"],
        old='<a href="/sobre">Sobre nós</a>',
        new='<a href="/sobre" tabindex="3">Sobre nós</a>',
    ),
    Injection(
        name="empty_status_region",
        sc_ids=["4.1.3"],
        old="<p>Somos uma agencia digital brasileira focada em resultados.</p>",
        new="<p>Somos uma agencia digital brasileira focada em resultados.</p>\n"
        '    <div role="status"></div>',
    ),
]

COMBINATIONS: list[tuple[str, list[str]]] = [
    ("combo_alt_and_link", ["img_missing_alt", "link_generic_purpose"]),
    ("combo_form_and_heading", ["input_missing_label", "heading_skip"]),
    ("combo_three", ["img_generic_alt", "input_missing_label", "button_empty_name"]),
]


def _apply(template: str, injections: list[Injection]) -> str:
    """Aplica as injecoes no template base.

    O ``{styles}`` do template e preenchido junto: sem isso, 19 dos 21
    casos ficavam com o placeholder literal no ``<head>``.
    """
    html = template
    for injection in injections:
        if injection.old not in html:
            raise ValueError(f"trecho não encontrado para a injeção {injection.name!r}")
        html = html.replace(injection.old, injection.new, 1)
    return html.format(styles=BASE_STYLES)


def build_cases() -> list[EvalCase]:
    """Gera todos os casos sinteticos."""
    cases: list[EvalCase] = []

    def add(
        case_id: str,
        template: str,
        injections: list[Injection],
        *,
        kind: str = "synthetic",
        notes: str = "",
    ) -> None:
        html = _apply(template, injections) if injections else template.format(styles=BASE_STYLES)
        expected: list[str] = []
        for injection in injections:
            for sc_id in injection.sc_ids:
                if sc_id not in expected:
                    expected.append(sc_id)
        cases.append(
            EvalCase(
                id=case_id,
                suite="golden",
                kind=kind,
                url=f"https://exemplo.local/{case_id}",
                page_html=html,
                injected=[injection.name for injection in injections],
                expected_sc_ids=expected,
                notes=notes,
            )
        )

    by_name = {injection.name: injection for injection in INJECTIONS}

    # Paginas limpas (controle de falso positivo).
    add("clean_landing", CLEAN_LANDING, [], notes="Pagina sem violacoes conhecidas.")
    add("clean_article", CLEAN_ARTICLE, [], notes="Artigo sem violacoes conhecidas.")

    # Um caso por injecao, sobre a landing.
    for injection in INJECTIONS:
        add(f"synth_{injection.name}", CLEAN_LANDING, [injection])

    # Combinacoes.
    for combo_id, names in COMBINATIONS:
        add(f"synth_{combo_id}", CLEAN_LANDING, [by_name[name] for name in names])

    return cases


def save_cases(cases: list[EvalCase], path: Path) -> Path:
    """Salva os casos em JSONL."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(case.model_dump_json() + "\n")
    return path


def load_cases(path: Path) -> list[EvalCase]:
    """Le os casos de um JSONL."""
    cases: list[EvalCase] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                cases.append(EvalCase.model_validate_json(line))
    return cases


def dataset_summary(cases: list[EvalCase]) -> dict[str, Any]:
    """Resumo do conjunto para o README e o dashboard."""
    by_criterion: dict[str, int] = {}
    clean = 0
    for case in cases:
        if not case.expected_sc_ids:
            clean += 1
        for sc_id in case.expected_sc_ids:
            by_criterion[sc_id] = by_criterion.get(sc_id, 0) + 1
    return {
        "total": len(cases),
        "clean_cases": clean,
        "violation_cases": len(cases) - clean,
        "by_criterion": dict(sorted(by_criterion.items())),
    }


if __name__ == "__main__":  # pragma: no cover - utilidade de linha de comando
    target = Path(__file__).parent / "datasets" / "golden" / "synthetic.jsonl"
    generated = build_cases()
    save_cases(generated, target)
    print(json.dumps(dataset_summary(generated), ensure_ascii=False, indent=2))
    print(f"salvo em {target}")
