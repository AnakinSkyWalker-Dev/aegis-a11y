"""Schema estrito para Structured Output.

O modo estrito da API OpenAI (e o *tool use* forcado da Anthropic) exigem que
o JSON Schema seja "strict": todas as propriedades obrigatorias, sem
``additionalProperties``, sem campos ``default`` e sem ``title``. O Pydantic
gera um schema equivalente, porem com制冷-layers extras que o provedor recusa.

Este modulo normaliza o schema para que a saida do LLM seja sempre parseavel
sem fallback de regex.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, model_validator
from pydantic.fields import FieldInfo

from aegis.logging import get_logger

log = get_logger(__name__)

_UNSUPPORTED_KEYS = frozenset({"default", "title", "examples", "deprecated"})


def to_strict_schema(
    model: type[BaseModel],
    *,
    bounded: bool = True,
    relax: float = 1.0,
) -> dict[str, Any]:
    """Converte o JSON Schema de um modelo Pydantic em schema estrito.

    ``bounded=False`` remove os limites ``maxLength``. Eles existem para
    limitar o tamanho da geracao (crucial em modelo local, onde cada token
    custa segundos), mas alguns provedores de structured output nao aceitam
    ``maxLength`` no schema - nesse caso o limite pode ser desligado sem
    perder o resto do contrato.

    ``relax`` multiplica os limites por um fator de folga. Serve para a
    degradacao por estouro de schema: o provider aplica o ``maxLength`` como
    constraint e rejeita a geracao inteira quando o modelo passa do limite
    (o gpt-oss escreveu 427 caracteres num campo de 400). Um limite dobrado
    ainda **contem** a geracao - ao contrario de um schema sem limites, que
    deixa o modelo escrever ate o teto de tokens e produce JSON truncado.
    """
    raw = model.model_json_schema()
    cleaned: dict[str, Any] = _clean(raw)
    if not bounded:
        cleaned = _strip_bounds(cleaned)
    elif relax > 1.0:
        cleaned = _relax_bounds(cleaned, relax)
    return cleaned


def _relax_bounds(node: Any, factor: float) -> Any:
    """Multiplica recursivamente os limites ``maxLength`` por um fator."""
    if isinstance(node, dict):
        relaxed: dict[str, Any] = {}
        for key, value in node.items():
            if key == "maxLength" and isinstance(value, int):
                # Folga de um caractere: o provider conta a string gerada, e o
                # limite exato seria um caso de borda rejeitado sem motivo.
                relaxed[key] = int(value * factor) + 1
            else:
                relaxed[key] = _relax_bounds(value, factor)
        return relaxed
    if isinstance(node, list):
        return [_relax_bounds(item, factor) for item in node]
    return node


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


def measure_generation_lengths(text: str) -> dict[str, int]:
    """Mede o tamanho de cada campo de texto de uma geracao recusada.

    Quando o provider recusa a geracao por estouro de ``maxLength``, ele
    devolve o texto que recusou. Medir o que o modelo **realmente** escreveu
    e a unica forma de dimensionar o limite com dado, em vez de palpite.
    """
    lengths: dict[str, int] = {}
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return lengths

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{prefix}.{key}" if prefix else key)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{prefix}[{index}]")
        elif isinstance(node, str):
            lengths[prefix] = len(node)

    walk(payload, "")
    return lengths


def _max_len(field_info: FieldInfo) -> int | None:
    """Le o limite de tamanho declarado no campo (``max_length``)."""
    for meta in field_info.metadata:
        limit = getattr(meta, "max_length", None)
        if isinstance(limit, int):
            return limit
    return None


class TruncatingModel(BaseModel):
    """Base que trunca textos longos em vez de reprovar a resposta.

    O ``maxLength`` do schema existe para conter a geracao (crucial em modelo
    local, onde cada token leva segundos). Alguns providers aplicam esse
    limite de forma **estrita** e rejeitam a geracao com HTTP 400
    (``json_validate_failed``) quando o modelo passa alguns caracteres do
    limite - e.g. o gpt-oss respondeu 427 caracteres num campo de 400.

    Reprovar a auditoria inteira por causa de texto demais seria trocar
    qualidade tecnica por um detalhe de schema. Aqui o texto e truncado no
    limite declarado e a truncagem fica registrada no log: o resultado e
    levemente menor, mas o caso continua sendo avaliado.
    """

    @model_validator(mode="before")
    @classmethod
    def _truncate_overlong(cls, data: Any) -> Any:
        """Trunca os campos de texto que ultrapassaram o limite declarado."""
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        truncated: list[str] = []
        for name, field_info in cls.model_fields.items():
            value = payload.get(name)
            if not isinstance(value, str):
                continue
            limit = _max_len(field_info)
            if limit is not None and len(value) > limit:
                payload[name] = value[:limit].rstrip()
                truncated.append(name)
        if truncated:
            log.warning(
                "llm.output_truncated",
                model=cls.__name__,
                fields=",".join(truncated),
            )
        return payload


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
