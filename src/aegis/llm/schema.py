"""Schema estrito para Structured Output.

O modo estrito da API OpenAI (e o *tool use* forcado da Anthropic) exigem que
o JSON Schema seja "strict": todas as propriedades obrigatorias, sem
``additionalProperties``, sem campos ``default`` e sem ``title``. O Pydantic
gera um schema equivalente, porem com制冷-layers extras que o provedor recusa.

Este modulo normaliza o schema para que a saida do LLM seja sempre parseavel
sem fallback de regex.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

_UNSUPPORTED_KEYS = frozenset({"default", "title", "examples", "deprecated"})


def to_strict_schema(model: type[BaseModel], *, bounded: bool = True) -> dict[str, Any]:
    """Converte o JSON Schema de um modelo Pydantic em schema estrito.

    ``bounded=False`` remove os limites ``maxLength``. Eles existem para
    limitar o tamanho da geracao (crucial em modelo local, onde cada token
    custa segundos), mas alguns provedores de structured output nao aceitam
    ``maxLength`` no schema - nesse caso o limite pode ser desligado sem
    perder o resto do contrato.
    """
    raw = model.model_json_schema()
    cleaned: dict[str, Any] = _clean(raw)
    if not bounded:
        cleaned = _strip_bounds(cleaned)
    return cleaned


def _strip_bounds(node: Any) -> Any:
    """Remove recursivamente as chaves ``maxLength``/``maxItems``."""
    if isinstance(node, dict):
        return {
            key: _strip_bounds(value)
            for key, value in node.items()
            if key not in {"maxLength", "maxItems"}
        }
    if isinstance(node, list):
        return [_strip_bounds(item) for item in node]
    return node


def _clean(node: Any) -> Any:
    """Remove chaves nao suportadas e normaliza ``required``/``additionalProperties``.

    O modo estrito (OpenAI ``strict``, Groq, tool-use da Anthropic) exige que
    **todo** campo esteja em ``required`` - inclusive os que tem valor padrao.
    O ``required`` original do Pydantic omite os campos com default, entao ele
    e descartado e recalculado a partir das ``properties``.
    """
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        has_properties = "properties" in node
        for key, value in node.items():
            if key in _UNSUPPORTED_KEYS:
                continue
            if has_properties and key == "required":
                # Recalculado abaixo, a partir das properties.
                continue
            if key == "properties" and isinstance(value, dict):
                cleaned["properties"] = {name: _clean(prop) for name, prop in value.items()}
                cleaned["required"] = list(value.keys())
                cleaned["additionalProperties"] = False
                continue
            cleaned[key] = _clean(value)
        return cleaned
    if isinstance(node, list):
        return [_clean(item) for item in node]
    return node
