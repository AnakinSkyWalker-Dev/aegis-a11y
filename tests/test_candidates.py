"""Testes das regras deterministicas de candidatos."""

from __future__ import annotations

from collections.abc import Callable

from aegis.agent.candidates import Candidate, generate_candidates, summarize_candidates
from aegis.collect.crawler import PageSnapshot


def _kinds(candidates: list[Candidate]) -> set[str]:
    return {candidate.kind for candidate in candidates}


def test_imagem_sem_alt_e_candidata(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [{"selector": "html > body > img", "tag": "img", "html": "<img src='a.png'>"}]
    )
    candidates = generate_candidates(snapshot)
    assert "image_missing_alt" in _kinds(candidates)


def test_imagem_decorativa_com_alt_vazio_nao_e_candidata(
    snapshot_factory: Callable[..., PageSnapshot],
) -> None:
    snapshot = snapshot_factory(
        [
            {
                "selector": "html > body > img",
                "tag": "img",
                "html": "<img src='a.png' alt=''>",
                "attributes": {"alt": ""},
            }
        ]
    )
    candidates = generate_candidates(snapshot)
    assert "image_missing_alt" not in _kinds(candidates)
    assert "image_generic_alt" not in _kinds(candidates)


def test_alt_generico_e_candidato(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {
                "selector": "html > body > img",
                "tag": "img",
                "attributes": {"alt": "imagem"},
                "html": "<img src='a.png' alt='imagem'>",
            }
        ]
    )
    assert "image_generic_alt" in _kinds(generate_candidates(snapshot))


def test_link_generico_e_candidato(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {
                "selector": "html > body > a",
                "tag": "a",
                "text": "clique aqui",
                "accessible_name": "clique aqui",
                "attributes": {"href": "/x"},
                "html": "<a href='/x'>clique aqui</a>",
            }
        ]
    )
    assert "link_generic_purpose" in _kinds(generate_candidates(snapshot))


def test_campo_sem_rotulo_e_candidato(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {
                "selector": "html > body > input",
                "tag": "input",
                "attributes": {"type": "email", "name": "email"},
                "html": "<input type='email' name='email'>",
            }
        ]
    )
    candidates = generate_candidates(snapshot)
    unlabeled = [c for c in candidates if c.kind == "unlabeled_field"]
    assert unlabeled
    assert "3.3.2" in unlabeled[0].suspected_sc_ids


def test_campo_com_label_nao_e_candidato(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {
                "selector": "html > body > input",
                "tag": "input",
                "accessible_name": "E-mail",
                "attributes": {"type": "email", "id": "email"},
                "html": "<label for='email'>E-mail</label><input id='email' type='email'>",
            }
        ]
    )
    assert "unlabeled_field" not in _kinds(generate_candidates(snapshot))


def test_salto_de_nivel_de_titulo_e_candidato(
    snapshot_factory: Callable[..., PageSnapshot],
) -> None:
    snapshot = snapshot_factory(
        [
            {"selector": "h1", "tag": "h1", "text": "Titulo"},
            {"selector": "h4", "tag": "h4", "text": "Subtitulo"},
        ]
    )
    assert "heading_level_skip" in _kinds(generate_candidates(snapshot))


def test_id_duplicado_e_candidato(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {"selector": "a#x", "tag": "a", "attributes": {"id": "x"}, "text": "A"},
            {"selector": "b#x", "tag": "b", "attributes": {"id": "x"}, "text": "B"},
        ]
    )
    assert "duplicate_id" in _kinds(generate_candidates(snapshot))


def test_pagina_limpa_nao_gera_candidatos(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {"selector": "h1", "tag": "h1", "text": "Titulo"},
            {
                "selector": "a",
                "tag": "a",
                "text": "Ir para o contato",
                "accessible_name": "Ir para o contato",
                "attributes": {"href": "/contato"},
            },
        ]
    )
    assert generate_candidates(snapshot) == []


def test_resumo_por_criterio(snapshot_factory: Callable[..., PageSnapshot]) -> None:
    snapshot = snapshot_factory(
        [
            {"selector": "html > body > img", "tag": "img", "html": "<img src='a.png'>"},
        ]
    )
    summary = summarize_candidates(generate_candidates(snapshot))
    assert summary["total"] >= 1
    assert "1.1.1" in summary["by_criterion"]
