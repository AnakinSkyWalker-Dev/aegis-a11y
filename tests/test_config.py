"""Configuracao: valor vazio e defaults, e imports que o editor resolve.

Dois problemas reais:

1. O ``.env`` com todas as variaveis em branco (o checklist do que existe)
   quebrava a validacao: ``AEGIS_LLM_PROVIDER=`` virava string vazia e o
   provider nao aceitava valor nenhum. Agora vazio significa "nao
   configurado" e o padrao do projeto (Ollama local) vale.
2. ``aegis/mcp/__init__.py`` reexportava a instancia do servidor com o nome
   ``server``, que **sombreava** o modulo ``aegis.mcp.server``: o editor
   passava a resolver o import para o objeto e avisava "nao foi possivel
   resolver a importacao aegis.mcp.server". O mesmo acontecia com
   ``aegis.api.app``.
"""

from __future__ import annotations

import importlib
import pkgutil
import types
from pathlib import Path

import pytest

from aegis.config import Settings

ROOT = Path(__file__).resolve().parents[1]
ENV_EXAMPLE = ROOT / ".env.example"


def test_valor_vazio_usa_o_padrao(tmp_path: Path) -> None:
    """Variavel em branco = nao configurada: vale o padrao do projeto."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "AEGIS_LLM_PROVIDER=\nAEGIS_LLM_MODEL=\nAEGIS_CONFIDENCE_MIN=\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=env_file)
    assert settings.llm_provider == "ollama"
    assert settings.llm_model == "qwen3:8b"
    assert settings.confidence_min == 0.72


def test_env_de_exemplo_e_valido(tmp_path: Path) -> None:
    """O `.env.example` tem de servir de configuracao valida (tudo em branco)."""
    env_file = tmp_path / ".env.example"
    env_file.write_text(ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    settings = Settings(_env_file=env_file)
    assert settings.llm_provider == "ollama"
    assert settings.embedding_dim == 1024


def test_env_de_exemplo_tem_as_mesmas_variaveis_do_env() -> None:
    """O `.env` local lista as mesmas variaveis do `.env.example`."""
    if not (ROOT / ".env").exists():
        pytest.skip("sem .env local")
    example = {
        line.split("=", 1)[0].strip()
        for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.strip().startswith("#")
    }
    local = {
        line.split("=", 1)[0].strip()
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.strip().startswith("#")
    }
    assert local == example


def test_nenhum_modulo_e_sombreado() -> None:
    """`aegis.mcp.server` e `aegis.api.app` precisam resolver como modulo.

    Se um atributo do pacote tiver o mesmo nome de um submodule, o import
    passa a resolver para o objeto - e o editor avisa que o import nao pode
    ser resolvido.
    """
    import aegis

    shadowed: list[str] = []
    for module_info in pkgutil.walk_packages(aegis.__path__, "aegis."):
        importlib.import_module(module_info.name)
        package_name = module_info.name.rsplit(".", maxsplit=1)[0]
        attribute_name = module_info.name.rsplit(".", maxsplit=1)[1]
        package = importlib.import_module(package_name)
        attribute = getattr(package, attribute_name, None)
        if attribute is not None and not isinstance(attribute, types.ModuleType):
            shadowed.append(f"{module_info.name} -> {type(attribute).__name__}")
    assert shadowed == []


def test_import_do_servidor_mcp_resolve_como_modulo() -> None:
    """`import aegis.mcp.server` tem de devolver o modulo."""
    module = importlib.import_module("aegis.mcp.server")
    assert isinstance(module, types.ModuleType)
    assert hasattr(module, "run_server")
