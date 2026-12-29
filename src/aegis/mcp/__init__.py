"""Servidor MCP do Aegis."""

from __future__ import annotations

# O nome do modulo (`aegis.mcp.server`) nao pode ser sombreado por um
# atributo do pacote: o editor passaria a resolver `aegis.mcp.server` para o
# objeto, e nao para o modulo, e o import deixa de ser resolvido.
from aegis.mcp.server import mcp_server, run_server

__all__ = ["mcp_server", "run_server"]
