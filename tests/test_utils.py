"""Testes de normalizacao de URL e utilitarios gerais."""

from __future__ import annotations

import pytest

from aegis.utils import normalize_url


def test_normalize_url_adiciona_https_quando_falta_esquema() -> None:
    """Dominio nu ganha https:// automaticamente."""
    assert normalize_url("store.renext.com.br") == "https://store.renext.com.br/"


def test_normalize_url_preserva_caminho_e_query() -> None:
    """Caminho, query e protocolo explicito sao preservados."""
    assert (
        normalize_url("store.renext.com.br/produtos?pagina=2#topo")
        == "https://store.renext.com.br/produtos?pagina=2"
    )
    assert normalize_url("http://exemplo.com/a/") == "http://exemplo.com/a"
    assert normalize_url("https://exemplo.com/") == "https://exemplo.com/"


def test_normalize_url_rejeita_url_invalida() -> None:
    """Entrada vazia ou sem host valido continua falhando explicitamente."""
    with pytest.raises(ValueError, match="URL inválida"):
        normalize_url("   ")
    with pytest.raises(ValueError, match="URL inválida"):
        normalize_url("ftp://exemplo.com")
    with pytest.raises(ValueError, match="URL inválida"):
        normalize_url("https://")
