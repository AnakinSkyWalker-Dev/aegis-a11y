"""Testes da degradacao sem visao e do no de decisao deterministico.

O modelo local padrao nao aceita imagem. O agente precisa degradar o prompt
(m saying "there is no screenshot") em vez de anexar imagem e tomar erro 400
- e jamais afirmar ao modelo que existe uma captura que nao existe.
"""

from __future__ import annotations

from aegis.agent.candidates import Candidate
from aegis.agent.prompts import investigate_prompt, verify_prompt
from aegis.llm.client import LLMResponse


def _candidate() -> Candidate:
    """Candidato minimo."""
    return Candidate(
        id="c1",
        element_index=0,
        selector="main > img",
        kind="img_sem_alt",
        suspected_sc_ids=["1.1.1"],
        signal="imagem sem texto alternativo",
        html='<img src="grafico.png">',
        text="",
        accessible_name="",
    )


def test_prompt_sem_visao_declara_a_ausencia_de_captura() -> None:
    """Sem visao, o prompt nao pode prometer uma captura de tela."""
    prompt = investigate_prompt(_candidate(), [], multimodal=False)
    assert "NAO ha captura de tela disponivel" in prompt
    assert "A captura de tela do elemento" not in prompt
    assert "contraste" in prompt


def test_prompt_com_visao_anuncia_a_captura() -> None:
    """Com visao, o prompt avisa que a captura acompanha a mensagem."""
    prompt = investigate_prompt(_candidate(), [], multimodal=True)
    assert "A captura de tela do elemento" in prompt
    assert "NAO ha captura de tela" not in prompt


def test_prompt_de_verificacao_tambem_degrada() -> None:
    """O no de verificacao usa a mesma honestidade visual."""
    prompt = verify_prompt(_candidate(), "achado", [], multimodal=False)
    assert "NAO ha captura de tela disponivel" in prompt
    assert verify_prompt(_candidate(), "achado", [], multimodal=True).startswith(
        "Um achado de acessibilidade"
    )


class _SemVisao:
    """Cliente que declara nao suportar imagem."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def supports_vision(self, model: str) -> bool:
        return False

    def complete(self, **kwargs: object) -> LLMResponse:
        self.prompts.append(str(kwargs.get("prompt", "")))
        return LLMResponse(text="{}", model=str(kwargs.get("model", "")))


def test_agente_nao_anexa_imagem_sem_suporte() -> None:
    """Com um cliente sem visao, nenhuma imagem deve ser enviada."""
    from aegis.agent.nodes import AuditAgent
    from aegis.config import Settings
    from aegis.models import NormativeChunk
    from aegis.rag.index import HybridRetriever

    chunk = NormativeChunk(
        id="c1",
        source="WCAG 2.2",
        sc_id="1.1.1",
        title="Non-text Content",
        kind="normative",
        text="Todos os conteudos nao textuais tem alternativa textual.",
    )

    class _Embedder:
        dim = 8
        identity = "fake:8"

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[0.1] * 8 for _ in texts]

    retriever = HybridRetriever([chunk], embedder=_Embedder(), reranker=None)
    client = _SemVisao()
    settings = Settings(_env_file=None)
    agent = AuditAgent(llm=client, retriever=retriever, settings=settings)

    assert agent._vision_enabled(settings.model_for("investigate")) is False
