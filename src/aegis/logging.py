"""Logging estruturado.

O Aegis nao usa ``print``: todo log passa por aqui, em JSON (producao) ou em
formato legivel (terminal), sempre com request_id para correlacao.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

_CONFIGURED = False
_CONFIGURED_STREAM: Any = None


def configure_logging(
    *,
    level: str = "INFO",
    json_output: bool | None = None,
    stream: Any = None,
) -> None:
    """Configura structlog + logging stdlib.

    ``stream`` permite mandar o log para ``stderr``. Isso e **obrigatorio**
    no servidor MCP com transporte stdio: ali o stdout e o canal do
    JSON-RPC, e um log no stdout corrompe o protocolo - o cliente tenta
    interpretar a linha de log como mensagem e a conexao cai.
    """
    global _CONFIGURED, _CONFIGURED_STREAM

    target = stream if stream is not None else sys.stdout
    if _CONFIGURED and _CONFIGURED_STREAM is target:
        return

    if json_output is None:
        json_output = not target.isatty()

    logging.basicConfig(format="%(message)s", stream=target, level=level.upper(), force=True)
    for noisy in ("httpx", "httpcore", "urllib3", "openai", "anthropic", "aiosqlite"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if json_output
        else structlog.dev.ConsoleRenderer(colors=target.isatty())
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(file=target),
        cache_logger_on_first_use=True,
    )
    _CONFIGURED = True
    _CONFIGURED_STREAM = target


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Retorna um logger estruturado vinculado a um nome de modulo.

    A configuracao existente **nao** e sobrescrita: quem configurou antes
    (por exemplo o servidor MCP, que precisa de stderr) define o destino.
    """
    if not _CONFIGURED:
        configure_logging()
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger


def bind_request(request_id: str, **kwargs: Any) -> Any:
    """Vincula contexto (request_id, url, ...) aos logs da execucao."""
    if not _CONFIGURED:
        configure_logging()
    return structlog.contextvars.bind_contextvars(request_id=request_id, **kwargs)
