"""O backend offline precisa produzir payload que o schema aceita.

Regressao real: o sintetizador do backend deterministico (`FakeLLM`) nao
resolvia as referencias ``$ref`` do schema, nem os ``anyOf`` dos campos
opcionais, nem o ``maxLength`` das strings. O resultado era um payload com
uma **string** no lugar de um objeto e um texto acima do limite - e o gate
offline falhava em todos os 21 casos.

Falhava, e nao quebrava, porque antes do ADR 0005 a falha de parsing virava
abstencao: o gate media zero de recall e aprovava. A separacao entre
abstencao epistemica e falha tecnica (ADR 0005) transformou esse bug
escondido em erro de execucao visivel - e o gate passou a reprovar.

Estes testes fixam o backend: o payload sintetizado tem de **validar** contra
o modelo Pydantic de cada no.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from aegis.agent.schemas import (
    InvestigationVerdict,
    TriageBatch,
    VerificationVerdict,
)
from aegis.llm.client import _synthesize_payload
from aegis.llm.schema import to_strict_schema


def _payload(model: type[BaseModel]) -> dict[str, Any]:
    """Gera o payload sintetico do backend para um schema."""
    schema = to_strict_schema(model)
    return _synthesize_payload(schema, "prompt-de-teste")


def test_payload_da_triagem_valida() -> None:
    """A triagem tem um array de objetos - o sintetizador tem de resolver o $ref."""
    payload = _payload(TriageBatch)
    batch = TriageBatch.model_validate(payload)
    assert batch.decisions
    assert isinstance(batch.decisions[0].candidate_id, str)


def test_payload_da_investigacao_valida() -> None:
    """Enums (nivel, severidade) e campos opcionais precisam sair corretos."""
    payload = _payload(InvestigationVerdict)
    verdict = InvestigationVerdict.model_validate(payload)
    assert verdict.sc_id
    assert verdict.level is not None
    assert verdict.severity is not None


def test_payload_da_verificacao_valida() -> None:
    """O veredito tem de sair no vocabulario valido (confirmed/refuted/inconclusive)."""
    payload = _payload(VerificationVerdict)
    verdict = VerificationVerdict.model_validate(payload)
    assert verdict.verdict in {"confirmed", "refuted", "inconclusive"}


def test_texto_sintetico_respeita_o_max_length() -> None:
    """O texto gerado cabe no limite declarado pelo schema."""
    payload = _payload(VerificationVerdict)
    schema = to_strict_schema(VerificationVerdict)
    limit = schema["properties"]["candidate_id"]["maxLength"]
    assert len(payload["candidate_id"]) <= limit
