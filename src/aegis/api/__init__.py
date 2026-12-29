"""API HTTP do Aegis.

O modulo da aplicacao e ``aegis.api.app`` e a instancia ASGI e
``aegis.api.app:app`` (o que o uvicorn recebe). O pacote **nao** reexporta a
instancia com o nome ``app``: isso sombrearia o modulo ``aegis.api.app`` no
namespace do pacote, e o editor passaria a resolver ``aegis.api.app`` para o
objeto em vez do modulo.
"""

from __future__ import annotations

__all__: list[str] = []
