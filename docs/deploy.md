# Guia de deploy

O Aegis é **provider-agnostic**: o mesmo código roda com o modelo local
(Ollama) ou com um modelo hospedado. A escolha muda três coisas - latência,
custo e onde os dados da página auditada transitam. O resto é idêntico.

## Demo pública (Streamlit Community Cloud)

**https://aegis-a11y.streamlit.app** — deploy gratuito do dashboard
(`dashboard/app.py`, Python 3.12, dependências em `requirements.txt`), conectado
ao repositório `AnakinSkyWalker-Dev/aegis-a11y` na branch `main`. Cada push
atualiza o app automaticamente.

No plano gratuito não há Ollama local, Chromium nem chaves de API por padrão:
a aba **Corpus** e a busca no corpus normativo funcionam; para auditorias
completas no app público é preciso configurar um provider hospedado e um
ambiente com navegador.

## Opção A — tudo local (privacidade, custo zero)

```bash
# 1. daemon do Ollama com o modelo
ollama serve
ollama pull qwen3:8b

# 2. o Aegis
cp .env.example .env      # ajuste se quiser
make install
aegis doctor              # confere o ambiente
aegis audit https://exemplo.com
```

Nada sai da máquina: nem o HTML auditado, nem a evidência. Custo por token:
zero.

### Em Docker

```bash
docker compose up -d
docker compose exec ollama ollama pull qwen3:8b
```

- API: <http://localhost:8000/docs>
- Dashboard: <http://localhost:8501>

## Opção B — modelo hospedado (latência)

```bash
# .env
AEGIS_LLM_PROVIDER=openai
AEGIS_LLM_BASE_URL=https://api.openai.com/v1
AEGIS_LLM_API_KEY=sk-...
AEGIS_LLM_MODEL=gpt-5.4-mini
AEGIS_LLM_MODEL_TRIAGE=gpt-5.4-nano
AEGIS_LLM_MODEL_INVESTIGATE=gpt-5.4
AEGIS_LLM_MODEL_VERIFY=gpt-5.4
```

O mesmo grafo, os mesmos guardrails, os mesmos prompts. **O que muda é a
latência** — de minutos para segundos — e o custo por página (o relatório
traz `stats.cost_usd`).

Qualquer endpoint compatível com a API OpenAI funciona: DeepSeek, Groq,
Gemini (modo compatível), vLLM, LM Studio, Together, OpenRouter.

### Limites de provider que derrubam a auditoria

Quatro limites reais, medidos em 2026-12-29, e o que fazer em cada caso.

| Sintoma | Causa | Solução |
|---|---|---|
| HTTP 400 `messages[1].content must be a string` | o modelo não aceita `image_url` (gpt-oss, llama-3, qwen em texto puro) | **automático**: o agente refaz a chamada sem imagem e declara a ausência de captura no prompt |
| HTTP 400 `json_validate_failed` (`maxLength: got 427, want 400`) | o provider aplica o `maxLength` do schema como constraint e recusa a geração | **automático**: o agente repete a chamada com o dobro dos limites e trunca o texto que vier (ver [ADR 0006](adr/0006-estouro-de-schema-e-degradacao.md)) |
| HTTP 429 `expected output tokens exceed the enforced limit` | o provider tem teto de tokens de **saída** por requisição (Groq: 1.000) | `AEGIS_LLM_MAX_TOKENS_TRIAGE=900` e `..._INVESTIGATE=900`, `..._VERIFY=900` |
| HTTP 429 `Rate limit reached ... tokens per minute` | cota por minuto do provider (Groq: 8.000 TPM no gpt-oss) | **automático**: o cliente espera o tempo que o provider anuncia ("try again in 4.7s") e repete |

Os dois últimos estão no mesmo botão: **teto de tokens por nó** e
**espera por cota** são agora configuração, não código.

```bash
# .env — provider com teto apertado de tokens
AEGIS_LLM_MAX_TOKENS_TRIAGE=900
AEGIS_LLM_MAX_TOKENS_INVESTIGATE=900
AEGIS_LLM_MAX_TOKENS_VERIFY=900

# .env — provider de texto puro (sem imagem)
AEGIS_LLM_VISION=off
```

`AEGIS_LLM_VISION` aceita `auto` (padrão), `on` e `off`. Com `off`, o agente
nunca anexa a captura — o modo mais barato para provider de texto.

## Opção C — modelo local maior, em GPU

Com GPU, o modo local deixa de ser "demonstração" e vira produção:

```bash
# .env
AEGIS_LLM_PROVIDER=ollama
AEGIS_LLM_BASE_URL=http://localhost:11434
AEGIS_LLM_MODEL=qwen3:14b        # ou llama3.3:70b
AEGIS_LLM_CONTEXT_WINDOW=16384
AEGIS_LLM_KEEP_ALIVE=1h
```

## Embeddings e reranker

| Provider | Quando usar | Observação |
|---|---|---|
| `cohere` (padrão) | multilingual, corpus em português | `embed-multilingual-v3.0` (1024 dims) + `rerank-multilingual-v3.0` |
| `fastembed` | ar-gapped, sem cota de API | modelo ONNX local, sem torch |
| `hash` | só testes | determinístico, **não** use em produção |

A chave do Cohere vem de `AEGIS_RERANKER_API_KEY` (alias `COHERE_API_KEY`).

```bash
# ar-gapped
pip install "aegis-a11y[local]"
# .env
AEGIS_EMBEDDING_PROVIDER=fastembed
AEGIS_RERANKER_PROVIDER=crossencoder
```

## Armazenamento

| Dado | Onde | Versionado |
|---|---|---|
| Corpus normativo | `corpus/corpus.jsonl` | **sim** (461 chunks) |
| Índice de embeddings | `.aegis/index/` | não (reconstruível) |
| Capturas de tela | `.aegis/artifacts/` | não |
| Relatórios | `.aegis/reports/` (SQLite) | não |
| Configuração | `.env` | **nunca** |

O índice é reconstruído a partir do corpus versionado: basta apagar
`.aegis/index/` e rodar de novo.

## Banco de dados

SQLite por padrão, sem infra:

```bash
AEGIS_DATABASE_URL=sqlite:///./.aegis/aegis.db
```

Para Postgres com `pgvector`:

```bash
pip install "aegis-a11y[postgres]"
AEGIS_DATABASE_URL=postgresql+psycopg://aegis:aegis@localhost:5432/aegis
```

## Em CI/CD

O workflow (`.github/workflows/ci.yml`) roda:

1. `ruff check` + `ruff format --check`
2. `mypy --strict`
3. `pytest` com cobertura
4. gate de avaliação **offline** (hermético: corpus do repo + embedder
   determinístico + backend falso)
5. conferência do corpus versionado

O gate offline verifica **estrutura** (o pipeline inteiro roda sem quebrar).
O gate de **qualidade** exige LLM real: rode `make eval-live` em um runner
com GPU ou com um provedor hospedado, e publique o resultado em
`docs/evals.md`.

## Checklist de publicação

- [ ] `make lint typecheck test` passa
- [ ] `make eval` (offline) passa
- [ ] `make corpus-check` passa
- [ ] `.env` **não** está no git (`git check-ignore .env`)
- [ ] Nenhuma chave em nenhum arquivo versionado
- [ ] `README.md` com os números **medidos** (não estimados)
- [ ] `docs/evals.md` com a data e o provider da medição
- [ ] `docker compose config` válido
- [ ] `uv build` gera sdist e wheel
- [ ] Segredos do repositório configurados para o CI (quando o gate live rodar)

## Limites conhecidos

- **A auditoria é bloqueante.** Com modelo local em CPU, uma auditoria pode
  levar minutos. Para produção, enfileire em worker.
- **A API não tem autenticação.** Fique na loopback ou coloque atrás de proxy.
- **O corpus envelhece.** Re-sincronize com a W3C periodicamente.
