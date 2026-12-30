"""Smoke test do servidor MCP do Aegis.

Sobe o servidor em stdio, lista as tools e chama as que nao exigem LLM
(``listar_criterios`` e ``buscar_norma``). Sem credencial e sem rede: o
pipeline e construido em modo offline.

Uso::

    python scripts/smoke_mcp.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


async def main() -> int:
    """Conecta no servidor MCP e exercita as tools de leitura."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = dict(os.environ)
    env["AEGIS_OFFLINE"] = "true"
    env["AEGIS_EMBEDDING_PROVIDER"] = "hash"
    env["AEGIS_EMBEDDING_MODEL"] = "hash"
    env["AEGIS_EMBEDDING_DIM"] = "512"
    env["AEGIS_RERANKER_PROVIDER"] = "none"

    failures: list[str] = []

    with TemporaryDirectory() as tmp:
        # Smoke hermetico: nao toca no indice nem nos dados reais do usuario.
        env["AEGIS_DATA_DIR"] = tmp
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "aegis.cli", "mcp"],
            env=env,
        )

        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                tools = await session.list_tools()
                names = [tool.name for tool in tools.tools]
                print("tools:", ", ".join(names))
                expected = {
                    "buscar_norma",
                    "listar_criterios",
                    "auditar_url",
                    "auditar_html",
                    "verificar_criterio",
                    "resumir_relatorio",
                }
                missing = expected - set(names)
                if missing:
                    failures.append(f"tools ausentes: {sorted(missing)}")

                listed = await session.call_tool("listar_criterios", {})
                print("listar_criterios ->", str(listed)[:220])

                searched = await session.call_tool(
                    "buscar_norma", {"consulta": "proposito do link"}
                )
                print("buscar_norma ->", str(searched)[:220])

    if failures:
        for failure in failures:
            print(f"[FALHA] {failure}")
        return 1
    print("[OK   ] servidor MCP respondeu")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
