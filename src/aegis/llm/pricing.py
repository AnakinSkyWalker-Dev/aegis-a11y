"""Estimativa de custo por chamada de LLM.

Os precos ficam em ``pricing.json`` (versionado) para que o custo reportado
seja reproduzivel e auditavel. O arquivo traz a data da ultima atualizacao e a
URL de origem.

Quando o modelo nao consta na tabela, o custo e reportado como ``0.0`` e
``price_known`` e ``False`` - o sistema **nunca inventa** um preco.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

PRICING_FILE = Path(__file__).with_name("pricing.json")


@lru_cache(maxsize=1)
def _pricing_table() -> dict[str, dict[str, dict[str, float]]]:
    """Carrega (e memoiza) a tabela de precos.

    O JSON tem duas camadas: provedor -> modelo -> {"in": ..., "out": ...}.
    As chaves de metadado (``_comment``, ``_updated``) ficam de fora.
    """
    if not PRICING_FILE.exists():  # pragma: no cover - arquivo empacotado
        return {}
    data = json.loads(PRICING_FILE.read_text(encoding="utf-8"))
    table: dict[str, dict[str, dict[str, float]]] = {}
    for provider, models in data.items():
        if provider.startswith("_") or not isinstance(models, dict):
            continue
        prices: dict[str, dict[str, float]] = {}
        for model, entry in models.items():
            if not isinstance(entry, dict):
                continue
            price: dict[str, float] = {str(key): value for key, value in entry.items()}
            prices[str(model)] = price
        table[provider] = prices
    return table


def _provider_for(model: str) -> str:
    """Infere o provedor a partir do prefixo do id do modelo."""
    if model.startswith("claude"):
        return "anthropic"
    if model.startswith(("gpt-", "o1", "o3", "o4", "text-embedding")):
        return "openai"
    if model.startswith("deepseek"):
        return "deepseek"
    if model.startswith("gemini"):
        return "gemini"
    if model.startswith(("embed-", "rerank-")):
        return "cohere"
    return "openai"


def _lookup(model: str) -> dict[str, float] | None:
    """Localiza a entrada de preco do modelo (com fallback de prefixo)."""
    table = _pricing_table()
    provider = _provider_for(model)
    provider_table = table.get(provider, {})

    if model in provider_table:
        return provider_table[model]

    # Fallback: modelo com sufixo de data (ex.: 'gpt-5.4-2026-03-05').
    base = model.split("-202")[0]
    if base in provider_table:
        return provider_table[base]

    # Fallback: familia do modelo (ex.: 'gpt-5.4-mini' -> 'gpt-5.4').
    for key in sorted(provider_table, key=len, reverse=True):
        if model.startswith(key):
            return provider_table[key]

    for other_provider, other_table in table.items():
        if other_provider == provider:
            continue
        if model in other_table:
            return other_table[model]
    return None


def price_known(model: str) -> bool:
    """O preco deste modelo e conhecido?"""
    return _lookup(model) is not None


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    """Custo estimado em USD para uma chamada."""
    entry = _lookup(model)
    if entry is None:
        return 0.0
    cost_in = tokens_in / 1_000_000 * float(entry.get("in", 0.0))
    cost_out = tokens_out / 1_000_000 * float(entry.get("out", 0.0))
    return round(cost_in + cost_out, 6)


def pricing_metadata() -> dict[str, Any]:
    """Metadados da tabela (data de atualizacao, por exemplo)."""
    if not PRICING_FILE.exists():  # pragma: no cover
        return {}
    data = json.loads(PRICING_FILE.read_text(encoding="utf-8"))
    return {
        "updated": data.get("_updated"),
        "sources": [
            "https://developers.openai.com/api/docs/pricing",
            "https://www.anthropic.com/pricing",
        ],
    }
