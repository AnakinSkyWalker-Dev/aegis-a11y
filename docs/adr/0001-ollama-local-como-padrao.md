# ADR 0001 — Provider-agnostic, com Ollama local como padrão

**Status:** aceito · **Data:** 2026-12-29

## Contexto

O Aegis é um auditor de acessibilidade que depende de um LLM. Duas restrições
reais moldaram a escolha:

1. A conta OpenAI e a conta Anthropic disponíveis **não têm crédito**
   (`credit_balance_exhausted`, `credit balance is too low`). Um projeto que
   só roda com API paga não é executável por quem vai avaliá-lo.
2. Auditoria de acessibilidade significa ler **páginas de terceiros** e
   guardar evidência (HTML, capturas). Mandar isso para um SaaS de terceiros
   é uma decisão de privacidade que o usuário deveria tomar conscientemente —
   não por default.

Ao mesmo tempo, um modelo de 8B rodando em CPU tem ~1 token/s: um agente de
4 nós sobre uma página seria lento demais para auditoria em lote.

## Decisão

O cliente de LLM é **provider-agnostic**, com três implementações:

| Provider | Endpoint | Papel |
|---|---|---|
| `ollama` | `/api/chat` (nativo) | **padrão** |
| `openai` | `/chat/completions` | qualquer compatível (DeepSeek, Groq, Gemini, vLLM…) |
| `anthropic` | `/v1/messages` | judge e provider alternativo |

O default do projeto é `ollama` com `qwen3:8b`:
`AEGIS_LLM_PROVIDER=ollama`, `AEGIS_LLM_BASE_URL=http://localhost:11434`.

O cliente Ollama usa o **endpoint nativo** (`/api/chat`), e não o modo
compatível com OpenAI, porque o nativo expõe o que o pipeline local precisa:
`format` com schema JSON direto, `options.num_ctx`/`num_predict`, `think=false`
e `messages[].images`.

## Consequências

**Boas.** Roda sem credencial, sem custo por token e sem rede. A auditoria
de uma página nunca vira dependência de API paga. Trocar de provider é uma
variável de ambiente — o grafo, os prompts e os guardrails não mudam.

**Ruins.** No hardware de referência (sem GPU, 15,7 GB de RAM) a latência é
de minutos por auditoria. Mitigações implementadas: `num_predict` por nó,
`num_ctx` de 8192, `keep_alive` de 30 min (evita recarregar o modelo a cada
chamada), `think=false` (o raciocínio dos modelos *thinking* multiplica o
tempo por token em CPU) e degradação sem visão.

**Neutras.** O modo local **não** é adequado para auditoria em lote em CPU.
Por isso o projeto também documenta e suporta modelos hospedados: a
diferença é de latência e custo, não de comportamento — as invariantes
vivem no código.

## Alternativas descartadas

- **Só OpenAI/Anthropic:** projeto não executável sem crédito.
- **Só Ollama:** impossibilita uso em produção com SLA.
- **Modo compatível com OpenAI contra o Ollama:** não expõe `think`,
  `num_predict` nem schema nativo; perderíamos controle de latência.
