"""Nome acessivel de elementos rotulados (regressao real).

O coletor resolvia a associacao ``<label for="...">`` **apenas** para
``<input>``. Um ``<textarea>`` ou ``<select>`` com rotulo ficava sem nome
acessivel, a regra deterministica de 4.1.2 disparava e o agente reportava uma
violacao em pagina que estava limpa - um falso positivo manufactured pelo
prprio coletor.

O teste usa o navegador de verdade (Playwright): o bug era do JavaScript de
extracao de DOM, e um snapshot montado a mao nao o pegaria.
"""

from __future__ import annotations

import asyncio

import pytest

from aegis.collect.crawler import PageCollector

HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="utf-8"><title>Formulario</title></head>
<body>
  <main>
    <label for="nome">Nome</label>
    <input id="nome" name="nome" type="text">
    <label for="mensagem">Mensagem</label>
    <textarea id="mensagem" name="mensagem"></textarea>
    <label for="cidade">Cidade</label>
    <select id="cidade"><option value="sp">Sao Paulo</option></select>
    <input id="sem-rotulo" name="sem-rotulo" type="text">
    <button type="submit">Enviar</button>
  </main>
</body>
</html>
"""


@pytest.mark.slow
def test_rotulo_associado_vira_nome_acessivel() -> None:
    """``label for`` nomeia input, textarea e select."""
    collector = PageCollector(wait_until="load")
    try:
        snapshot = asyncio.run(collector.capture_html(HTML, url="https://exemplo.local/form"))
    except Exception as exc:  # pragma: no cover - navegador ausente
        pytest.skip(f"Playwright/Chromium indisponivel: {exc}")

    names = {element.selector: element.accessible_name for element in snapshot.elements}
    assert names.get("#nome") == "Nome"
    assert names.get("#mensagem") == "Mensagem"
    assert names.get("#cidade") == "Cidade"
    assert names.get("#sem-rotulo", "") == ""


@pytest.mark.slow
def test_pagina_rotulada_nao_gera_candidato_de_nome_acessivel() -> None:
    """A regra de 4.1.2 nao pode acusar um campo que tem rotulo."""
    from aegis.agent.candidates import generate_candidates

    collector = PageCollector(wait_until="load")
    try:
        snapshot = asyncio.run(collector.capture_html(HTML, url="https://exemplo.local/form"))
    except Exception as exc:  # pragma: no cover - navegador ausente
        pytest.skip(f"Playwright/Chromium indisponivel: {exc}")

    candidates = generate_candidates(snapshot)
    sem_nome = [
        candidate
        for candidate in candidates
        if candidate.kind == "control_without_name" and candidate.selector != "#sem-rotulo"
    ]
    assert sem_nome == []
