"""Configuração central do Aegis.

Todas as chaves vêm de variáveis de ambiente (prefixo ``AEGIS_``) ou do arquivo
``.env``. Nenhuma credencial tem valor padrão - o sistema falha alto e explícito
quando uma peça essencial não está configurada.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EmbeddingProvider = Literal["openai", "cohere", "fastembed", "hash"]
RerankerProvider = Literal["cohere", "crossencoder", "none"]
LLMProvider = Literal["ollama", "openai", "anthropic"]
ObservabilityProvider = Literal["langfuse", "none"]
VisionMode = Literal["auto", "on", "off"]

PACKAGE_DIR = Path(__file__).resolve().parent


def _resolve_project_root() -> Path:
    """Raiz do projeto em modo fonte; diretorio atual quando instalado via wheel."""
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


PROJECT_ROOT = _resolve_project_root()
DEFAULT_DATA_DIR = PROJECT_ROOT / ".aegis"


class Settings(BaseSettings):
    """Configuração do Aegis (variáveis de ambiente ``AEGIS_*``)."""

    model_config = SettingsConfigDict(
        env_prefix="AEGIS_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Banco / persistência ------------------------------------------------
    database_url: str = Field(
        default=f"sqlite:///{DEFAULT_DATA_DIR / 'aegis.db'}",
        validation_alias=AliasChoices("AEGIS_DATABASE_URL", "DATABASE_URL"),
    )
    data_dir: Path = Field(default=DEFAULT_DATA_DIR)
    # Modo seco: o pipeline roda com backend deterministico (sem LLM, sem
    # rede). Serve para smoke test das interfaces e para install sem
    # credencial.
    offline: bool = Field(
        default=False, validation_alias=AliasChoices("AEGIS_OFFLINE", "AEGIS_OFFLINE_MODE")
    )

    # --- LLM principal -------------------------------------------------------
    # Padrao: Ollama local (custo zero, offline, privacidade). Para usar um
    # fornecedor de nuvem, troque o provider e a base_url.
    llm_provider: LLMProvider = Field(default="ollama")
    llm_base_url: str = Field(
        default="http://localhost:11434",
        validation_alias=AliasChoices("AEGIS_LLM_BASE_URL", "OPENAI_BASE_URL"),
    )
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("AEGIS_LLM_API_KEY", "OPENAI_API_KEY"),
    )
    llm_model: str = Field(
        default="qwen3:8b",
        validation_alias=AliasChoices("AEGIS_LLM_MODEL", "OPENAI_MODEL"),
    )
    # Modelos por no. Vazio = usa o modelo principal (padrao no modo local,
    # onde nao ha "modelo nano" nem "modelo forte" para escalar).
    llm_model_triage: str = Field(default="")
    llm_model_investigate: str = Field(default="")
    llm_model_verify: str = Field(default="")
    llm_timeout: int = Field(default=600, ge=5, le=3600)
    # Teto de tokens de saida por no. Alguns providers (Groq, Ollama em CPU)
    # limitam os tokens de saida por requisicao: pedir mais do que o teto e
    # rejeitado com 429 *antes* de qualquer token sair, e a chamada morre.
    llm_max_tokens_triage: int = Field(default=1200, ge=64, le=32000)
    llm_max_tokens_investigate: int = Field(default=2000, ge=64, le=32000)
    llm_max_tokens_verify: int = Field(default=1400, ge=64, le=32000)
    llm_max_tokens_judge: int = Field(default=1600, ge=64, le=32000)

    # --- LLM local (Ollama) --------------------------------------------------
    # Janela de contexto do modelo local: os prompts carregam trecho normativo
    # + HTML do elemento, entao 4096 (padrao do Ollama) trunca a evidencia.
    llm_context_window: int = Field(default=8192, ge=512, le=131072)
    # Mantem o modelo carregado na memoria entre chamadas (evita reload de ~15s).
    llm_keep_alive: str = Field(default="30m")
    # Desliga o modo de raciocinio dos modelos "thinking" (qwen3, glm):
    # em CPU-only o raciocinio multiplica o tempo por token sem melhorar o
    # resultado medido.
    llm_think: bool = Field(default=False)
    # auto = detecta pelo daemon (/api/show -> capabilities); on/off = forca.
    llm_vision: VisionMode = Field(default="auto")
    # Limites de tamanho na saida estruturada (maxLength no schema). Em modelo
    # local e o que impede a geracao de 2000 tokens a 1 token/s.
    # Desligue se o provedor nao aceitar maxLength no schema.
    llm_bounded_output: bool = Field(default=True)

    # --- LLM judge (outro fornecedor, por padrao) ---------------------------
    judge_provider: LLMProvider = Field(default="anthropic")
    judge_base_url: str = Field(
        default="https://api.anthropic.com",
        validation_alias=AliasChoices("AEGIS_JUDGE_BASE_URL", "ANTHROPIC_BASE_URL"),
    )
    judge_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("AEGIS_JUDGE_API_KEY", "ANTHROPIC_API_KEY"),
    )
    judge_model: str = Field(
        default="claude-sonnet-5-6",
        validation_alias=AliasChoices("AEGIS_JUDGE_MODEL", "ANTHROPIC_MODEL"),
    )
    # Quantos achados vao por lote do judge. E um parametro de provider:
    # alguns modelos tem teto de tokens de saida por requisicao (o
    # qwen3.8-27b do Groq recusa acima de 900 tokens), e um lote grande
    # demais faz a geracao ser truncada no meio do JSON.
    judge_batch_size: int = Field(default=6, ge=1, le=20)

    # --- Embeddings ----------------------------------------------------------
    # Cohere multilingue e o padrao: o corpus e em portugues e
    # ``text-embedding-3-small`` e so ingless.
    embedding_provider: EmbeddingProvider = Field(default="cohere")
    embedding_model: str = Field(
        default="embed-multilingual-v3.0",
        validation_alias=AliasChoices("AEGIS_EMBEDDING_MODEL", "OPENAI_EMBEDDING_MODEL"),
    )
    embedding_dim: int = Field(default=1024, ge=8)

    # --- Reranker ------------------------------------------------------------
    reranker_provider: RerankerProvider = Field(default="cohere")
    reranker_model: str = Field(default="rerank-multilingual-v3.0")
    reranker_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("AEGIS_RERANKER_API_KEY", "COHERE_API_KEY"),
    )
    reranker_top_k: int = Field(default=3, ge=1, le=20)

    # --- Observabilidade -----------------------------------------------------
    observability_provider: ObservabilityProvider = Field(default="langfuse")
    langfuse_public_key: str = Field(
        default="",
        validation_alias=AliasChoices("AEGIS_LANGFUSE_PUBLIC_KEY", "LANGFUSE_PUBLIC_KEY"),
    )
    langfuse_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("AEGIS_LANGFUSE_SECRET_KEY", "LANGFUSE_SECRET_KEY"),
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("AEGIS_LANGFUSE_HOST", "LANGFUSE_HOST"),
    )

    # --- Guardrails ----------------------------------------------------------
    confidence_min: float = Field(default=0.72, ge=0.0, le=1.0)
    max_candidates: int = Field(default=12, ge=1, le=100)
    max_evidence_chars: int = Field(default=4000, ge=200)

    # --- Coleta --------------------------------------------------------------
    user_agent: str = Field(
        default="aegis-a11y/0.1 (+https://github.com/AnakinSkyWalker-Dev/aegis-a11y)"
    )
    crawl_max_pages: int = Field(default=1, ge=1, le=500)
    crawl_viewport: str = Field(default="1280x900")
    crawl_timeout_ms: int = Field(default=30_000, ge=1000)
    crawl_wait_until: str = Field(default="networkidle")

    # --- Eval ----------------------------------------------------------------
    eval_suite: str = Field(default="golden")
    eval_judge_provider: str = Field(default="anthropic")

    @model_validator(mode="before")
    @classmethod
    def _vazio_usa_padrao(cls, data: Any) -> Any:
        """Valor em branco significa "nao configurado" (usa o padrao).

        Isso permite deixar o ``.env`` inteiramente preenchido com variaveis
        vazias: o arquivo serve de checklist do que existe, sem travar a
        execucao. Um ``AEGIS_LLM_PROVIDER=`` em branco, por exemplo, nao pode
        virar erro de validacao — volta a ser ``ollama``.
        """
        if isinstance(data, dict):
            return {
                key: value
                for key, value in data.items()
                if not (isinstance(value, str) and not value.strip())
            }
        return data

    @computed_field  # type: ignore[prop-decorator]
    @property
    def viewport_size(self) -> tuple[int, int]:
        """Viewport como (largura, altura) em pixels."""
        try:
            width, height = self.crawl_viewport.lower().split("x", maxsplit=1)
            return int(width), int(height)
        except ValueError as exc:  # pragma: no cover - erro de configuracao
            raise ValueError(
                f"AEGIS_CRAWL_VIEWPORT inválido: {self.crawl_viewport!r} (esperado 'LARGxALT')"
            ) from exc

    @computed_field  # type: ignore[prop-decorator]
    @property
    def storage_path(self) -> Path:
        """Diretorio de artefatos (capturas, relatorios, indices)."""
        path = self.data_dir / "artifacts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def model_for(self, node: str) -> str:
        """Modelo do no indicado (``triage``/``investigate``/``verify``).

        Modelo especifico vazio significa "use o modelo principal" - que e o
        caso normal no modo local, onde existe um unico modelo carregado.
        """
        specific = {
            "triage": self.llm_model_triage,
            "investigate": self.llm_model_investigate,
            "verify": self.llm_model_verify,
        }.get(node, "")
        return specific or self.llm_model

    def ensure_dirs(self) -> None:
        """Cria os diretorios de trabalho."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "corpus").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "index").mkdir(parents=True, exist_ok=True)

    def has_live_llm(self) -> bool:
        """Indica se existe um provedor de LLM realmente configurado.

        No modo local (Ollama) nao existe chave: o daemon e quem decide. O
        cliente falha alto e explicito se o daemon nao responder.
        """
        if self.llm_provider == "ollama":
            return True
        return bool(self.llm_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Instancia unica (cacheada) das configuracoes."""
    settings = Settings()
    settings.ensure_dirs()
    return settings
