# Aegis A11Y

[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://aegis-a11y.streamlit.app)
[![CI](https://github.com/AnakinSkyWalker-Dev/aegis-a11y/actions/workflows/ci.yml/badge.svg)](https://github.com/AnakinSkyWalker-Dev/aegis-a11y/actions/workflows/ci.yml)

**▶ Demo online: [aegis-a11y.streamlit.app](https://aegis-a11y.streamlit.app)**

**Auditor de acessibilidade web (WCAG 2.2 AA) com IA verificada em evidência.**

Um agente que encontra o que o `axe-core` não encontra — e que **abstém**
quando a evidência não sustenta a conclusão. Cada achado carrega seletor CSS,
recorte de tela e o trecho literal da norma; cada um passa por um nó que
tenta **refutá-lo** antes de virar relatório.

Roda **local** por padrão: modelo da sua máquina via Ollama, custo zero por
token, nenhum dado da página auditada sai do seu computador.

---

## O problema

`axe-core` é excelente e obrigatório. Medido pela Deque em 13.000+ páginas
(294.958 issues analisadas), ele detecta **57,38%** dos problemas reais de
acessibilidade — sobe para **80,39%** com testes guiados. Os **42,62%
restantes** exigem julgamento semântico: o texto do link diz para onde leva?
o rótulo do campo diz o que ele quer? a ordem do foco faz sentido?

Esse resto é trabalho de especialista humano, e é exatamente onde os agentes
de IA falham. Medido na W4A'26 (*On the Limits for Web Accessibility
Evaluation Using AI Agents*): agentes erram em **57,4%** das páginas
(avaliadores com navegador) ou **42,6%** (sistemas multi-agente), com melhor
F1 de 0,70. E quando a alucinação aparece, ela aparece com confiança:
~15% com GPT-4o, ~50% com GPT-3.5.

O Aegis não finge resolver isso com mais prompt. Ele resolve com **ancoragem**
e **disciplina epistêmica**.

## A tese

> O gargalo não é o modelo burro. É a falta de ancoragem e de disciplina.

Três invariantes, e nada sai no relatório sem os três:

| Invariante | O que significa | Onde mora |
|---|---|---|
| **Ancoragem** | todo achado tem seletor CSS, recorte e trecho normativo literal | `agent/guardrails.py` |
| **Verificação cética** | um nó inteiro existe para tentar **refutar** o achado | `agent/graph.py` |
| **Abstração calibrada** | abaixo do limiar, o sistema **abstém** — e declara o motivo | `agent/nodes.py` |

O nó `decide` **não chama LLM**. É a fronteira entre a opinião do modelo e o
que vira relatório: confere se o seletor existe na página capturada, se o
trecho citado bate com o HTML, se o critério existe no corpus e se a confiança
passa do limiar. Trocar de modelo **não muda** o contrato de saída.

## Como funciona

```
URL/HTML → COLETA (Playwright + axe-core, ordem real de foco)
        → CANDIDATOS (14 regras determinísticas nos gaps do axe)
        → RAG (BM25 + denso + RRF + rerank sobre 461 chunks / 87 critérios)
        → AGENTE (triage → investigate → verify → decide determinístico)
        → RELATÓRIO (JSON · HTML autocontido · SARIF 2.1.0)
```

O `decide` é determinístico de propósito — é lá que mora a garantia.

Detalhes: [`docs/architecture.md`](docs/architecture.md) ·
Decisões: [`docs/adr/`](docs/adr/)

## Começando (tudo local, 5 minutos)

```bash
# 1. modelo local
ollama serve
ollama pull qwen3:8b

# 2. o Aegis
git clone <url> && cd aegis-a11y
uv pip install -e ".[dev]"      # ou: make install
cp .env.example .env

# 3. conferir o ambiente
aegis doctor

# 4. auditar
aegis audit https://exemplo.com
```

O `.env` pode ficar com **todas as variáveis em branco**: em branco significa
"não configurado", e vale o padrão do projeto (Ollama local, `qwen3:8b`,
custo zero). Preencha só o que for usar.

Sem chave de API. Sem custo. Sem rede (depois do primeiro `ollama pull`).

### Other providers

```bash
# .env
AEGIS_LLM_PROVIDER=openai        # qualquer endpoint compatível com a API OpenAI
AEGIS_LLM_BASE_URL=https://api.openai.com/v1
AEGIS_LLM_API_KEY=sk-...
AEGIS_LLM_MODEL=gpt-5.4-mini
```

`ollama` (padrão) · `openai` (OpenAI, DeepSeek, Groq, Gemini, vLLM, LM Studio)
· `anthropic`. Detalhes em [`docs/deploy.md`](docs/deploy.md).

## Medições reais

Todas as medidas abaixo foram **executadas** neste repositório. Nada aqui é
estimativa. O relatório completo, com métricas por critério, está em
[`docs/evals.md`](docs/evals.md) — e o artefato JSON bruto de cada rodagem está
versionado em [`evals/results/`](evals/results/), de modo que todo número
publicado tem origem verificável.

<!-- METRICAS:INICIO -->

### Modo hospedado — 12 casos do golden, `openai/gpt-oss-120b` (Groq), medido em 2026-12-29

<!-- METRICAS-TABELA:INICIO -->

Modelo sob teste: `openai/gpt-oss-120b`. Casos: **12** (12 avaliados, 0 erro de execução). Tempo total: **413,7 s**, Abstenção: **5 de 10 decisões**. Alucinação: **0 de 5 achados**. Casos limpos no controle: **2**. Casos com violação: **10**.

| Métrica | Valor | Limiar | Estado |
|---|---|---|---|
| Precision por critério | 1,00 | ≥ 0,80 | **OK** |
| Recall por critério | 0,38 | ≥ 0,60 | abaixo |
| F1 por critério | 0,56 | - | - |
| Recall por caso | 0,50 | - | - |
| Taxa de falso positivo | 0,00 | ≤ 0,15 | **OK** |
| Taxa de abstenção | 0,50 | - | - |
| Taxa de alucinação | 0,00 | ≤ 0,05 | **OK** |
| Falhas técnicas do provider | 0,0 | ≥ 0,00 | **OK** |
| ECE | 0,06 | - | - |
| Custo por página (US$) | US$ 0,0000 | - | - |
| Latência por página | 34,4 s | - | - |
| Chamadas de LLM por página | 2,4 | - | - |

<!-- METRICAS-TABELA:FIM -->

**O que esses números dizem.** Precision **1,00**: quando o agente afirma, está
certo — nenhum achado cita HTML inexistente e nenhum falso positivo nas páginas
de controle. Alucinação **0,00** (0 de 5 achados).

A outra face da mesma moeda é a **taxa de abstenção 0,50**: 5 de 10 decisões
foram "não reporto", cada uma com o motivo declarado. O recall por critério
(0,38) e por caso (0,50) é o reflexo disso — três critérios com F1 **1,00**
(1.1.1, 2.4.4, 3.3.2), um com 0,67 (4.1.2) e cinco com recall zero, **todos por
abstenção, nenhum por erro**. O recall por critério fica abaixo do limiar de
0,60, e o gate reprova por isso: o número está medido e declarado, não
embelezado.

O ponto forte do sistema é essa combinação: **precision 1,00 com abstenção
explícita**. Um recall alto com precision baixa seria um sistema que chuta;
aqui o que o agente afirma é verificável e o que ele não consegue defender ele
não afirma.

**Sobre a recuperação.** O recall baixo não é culpa do modelo: era do
**indexador**. O BM25 indexava só o texto do chunk, e o texto normativo da
WCAG (`(Level AA) Headings and labels describe topic or purpose.`) **não
contém o id do critério** — uma consulta com `2.4.6` não tinha token capaz de
casar com o chunk da 2.4.6, e quatro critérios saíam com recall zero. A
correção (indexar `id + título + texto`, com o índice versionado para não ser
reaproveitado quando a estratégia muda) está medida no nível da recuperação,
em [`docs/evals.md`](docs/evals.md) — o A/B no nível da suíte inteira não foi
publicado, porque exigiria trocar o modelo no meio da comparação.

### O que a própria medição ensinou

Quatro armadilhas que só aparecem quando alguém **roda** a avaliação:

1. **Falha técnica não é abstenção.** Quando a cota do provider estourou
   (HTTP 429), o harness contava a falha como se o agente tivesse se recusado a
   reportar: recall caía, taxa de abstenção disparava e a alucinação parecia
   "perfeita" — porque quase nada havia sido auditado. Agora `Abstention.kind`
   separa **`epistemic`** (decisão do agente) de **`technical`** (provider
   fora do ar): falha vira **erro de execução** e sai das métricas de
   qualidade. Ver [ADR 0005](docs/adr/0005-falha-tecnica-nao-e-abstencao.md).
2. **A página "limpa" do controle não era limpa.** O coletor resolvia
   `<label for="...">` apenas para `<input>`; um `<textarea>` rotulado ficava
   sem nome acessível, a regra de 4.1.2 disparava e o agente reportava
   violação em 19 dos 21 casos. O falso positivo era **fabricado pelo próprio
   coletor**. Hoje `scripts/check_dataset.py` falha o CI se uma página de
   controle não estiver limpa de verdade.
3. **Um limite que nós escrevemos pode reprovar o caso.** O provider aplicou o
   `maxLength` do schema como constraint e devolveu HTTP 400
   `json_validate_failed` porque o modelo escreveu 427 caracteres num campo
   declarado com 400. A justificativa estava correta — o limite é que era curto
   demais. Agora a chamada é repetida **com folga nos limites** e o texto que
   vier é truncado, em vez de o caso virar erro de execução. Ver
   [ADR 0006](docs/adr/0006-estouro-de-schema-e-degradacao.md).
4. **"Mesma dimensão" não é "mesmo vetor".** O índice de embeddings é validado
   por dimensão e versão da estratégia — e dois embedders com 1024 dimensões
   vivem em espaços vetoriais diferentes. A medição local comparou a consulta
   de um provider com o corpus de outro, em silêncio e sem log. Agora o
   `meta.json` grava a **identidade** do embedder (provedor, modelo,
   dimensão) e o índice é descartado quando ela não bate.

Todos os bugs estão no histórico do repositório porque foram encontrados por
medição — não por leitura de código.

### Modo local — Ollama `qwen3:8b`, CPU-only, sem GPU

Rodagem de 3 casos do golden, **sem nenhuma credencial** (artefato em
[`evals/results/medicao-2-local.json`](evals/results/medicao-2-local.json)):

| Medida | Valor |
|---|---|
| Latência por página | **717,1 s** (12,0 min) |
| Chamadas de LLM por página | 2,0 |
| Achados reportados | **0** |
| Abstenções | **2 de 2 decisões** |
| Falhas técnicas | **0** |
| Custo por página | **US$ 0,0000** |

E o limite de hardware, medido chamada a chamada
([`docs/architecture.md`](docs/architecture.md)):

| Medida | Valor |
|---|---|
| Latência de uma chamada do nó `investigate` | **144,9 s** |
| Throughput | 1,29 token/s (223 in / 187 out) |
| Custo por token | **zero** |

**A leitura honesta.** O modo local é o padrão do projeto — custo zero,
offline, sem dado da página auditada fora da máquina — e nesta rodada ele
**abstém em vez de afirmar**: zero falso positivo, zero alucinação, zero
achado, recall 0,00. O contrato de abstração funcionou (a recusa foi
`epistemic`, não erro: 0 falhas técnicas, e o log mostra o modelo propondo e
a barreira determinística reteve). Mas com um 8B em CPU a evidência não
sustentou nenhuma conclusão. **Quem precisa de achado usa provider
hospedado** — ou um modelo local maior, com GPU. As invariantes do agente são
as mesmas nos dois casos: o que muda é a capacidade do modelo de sustentar a
conclusão.

### Gate offline (hermético)

21 casos, backend determinístico, sem rede e sem credencial: **108,2 s** de
harness (**126,9 s** de relógio), **0 erro de execução**, saída do gate com
código 0.

<!-- METRICAS:FIM -->

## O que o agente encontra que o axe não encontra

O `axe-core` tem **0% de cobertura automática** em 2.4.3 (Focus Order) e
cobertura parcial em 2.4.4, 2.4.6, 3.3.1 e 4.1.3. São exatamente os
critérios que o Aegis ataca com regras determinísticas de coleta:

- **2.4.3 Focus Order** — a ordem de foco é **medida** (o coletor pressiona
  `Tab` de verdade no navegador), nunca inferida do DOM.
- **2.4.4 Link Purpose** — o contexto do link entra no prompt; o modelo
  julga o texto **no contexto**, não a string isolada.
- **4.1.3 Status Messages** — `role="status"`/`aria-live` verificados contra
  o elemento que realmente anuncia a mudança.
- **1.3.1 Info and Relationships** — tabela sem cabeçalho, lista sem marcação,
  vínculo sem relação semântica.

As métricas do agente são medidas **separadas** das do axe: somar os dois
inflaria o resultado. Ver [ADR 0004](docs/adr/0004-metricas-separadas-do-axe.md).

## Interfaces

**CLI**

```bash
aegis doctor              # diagnóstico do ambiente
aegis corpus build        # (re)constrói o corpus normativo
aegis audit URL           # audita e grava JSON + HTML (+ SARIF)
aegis eval --offline      # gate de avaliação (hermético)
aegis serve               # API HTTP
aegis mcp                 # servidor MCP (stdio)
```

**API HTTP** — `POST /audit`, `GET /audits`, `GET /audits/{id}.html`,
`GET /audits/{id}.sarif`, `GET /corpus/search`, `GET /metrics`.
Referência: [`docs/api.md`](docs/api.md).

**MCP** — seis tools: `buscar_norma`, `listar_criterios`, `auditar_url`,
`auditar_html`, `verificar_criterio`, `resumir_relatorio`. É o modo de uso
para agentes de código: o editor audita a página que está na tela.

**Dashboard** — Streamlit: auditar, histórico, corpus, sobre. Online em
**[aegis-a11y.streamlit.app](https://aegis-a11y.streamlit.app)** (a aba Corpus
funciona sem credencial; auditorias completas no plano gratuito exigem
configurar um provider de LLM e Chromium).

## Repositório

```
src/aegis/
  collect/    Playwright, axe-core, extração de DOM, recorte de imagem
  rag/        corpus (W3C + lei BR), BM25 + denso + RRF + rerank
  llm/        clientes (Ollama/OpenAI/Anthropic/Fake), embeddings, preços
  agent/      grafo LangGraph, nós, prompts, guardrails, regras
  report/     HTML autocontido, SARIF 2.1.0
  api/  mcp/  config.py  models.py  pipeline.py  cli.py
corpus/       corpus normativo versionado (461 chunks, 87 critérios)
evals/        dataset golden (21 casos), métricas, harness, judge
docs/         arquitetura, dados, API, segurança, deploy, ADRs
```

## Desenvolvimento

```bash
make install       # dependências
make lint          # ruff
make typecheck     # mypy --strict
make test          # pytest
make eval          # gate offline (hermético: sem rede, sem credencial)
make eval-live     # suite golden com LLM real
make corpus-check  # integridade do corpus versionado
make dataset-check # conjunto golden: páginas de controle realmente limpas
make help          # todos os alvos
```

CI em quatro jobs: qualidade (lint + tipos + testes + build), **gate de
avaliação offline** (hermético), conferência do corpus e conferência do
conjunto golden.

## Limitações — leia antes de usar em produção

- **Não substitui avaliação manual com especialista.** É triagem com evidência
  verificável. A WCAG-EM continua sendo o padrão de referência.
- **O conjunto golden é sintético** (21 casos, ground truth por construção).
  Mede o agente, não a generalização para páginas reais. Ver
  [`docs/data.md`](docs/data.md).
- **No hardware de referência (sem GPU) o modelo local é lento** — a chamada
  de investigação mede ~145 s e uma página completa, ~12 min (Rodagem 2). E o
  modelo local de 8B **abstém em vez de reportar** nessa configuração: para
  auditoria em lote, use um provider hospedado; as invariantes do agente são as
  mesmas.
- **A API não tem autenticação** e **não filtra destino de URL** (SSRF):
  mantenha na loopback ou coloque atrás de proxy.
- **O corpus envelhece.** Re-sincronize com a W3C periodicamente.

## Por que este projeto existe

Para quem vai contratar um dev de IA, a pergunta não é "o modelo acerta?".
É: **"como eu sei que o que ele afirma é verdade?"** O Aegis é uma resposta
construtiva a essa pergunta — com código, com medições e com abstração
honesta quando a evidência não basta.

## English summary

**Aegis A11Y** is a WCAG 2.2 AA web accessibility auditor built around
*verifiable evidence* instead of model confidence. It runs a four-node agent
(triage → investigate → verify → decide) where the final node is
**deterministic**: findings only ship if the CSS selector resolves on the
captured page, the quoted excerpt matches the captured HTML, the success
criterion exists in the versioned normative corpus, and confidence clears the
threshold. Otherwise the system **abstains** and says why.

The default provider is a **local Ollama model** (`qwen3:8b`) — zero cost per
token, fully offline, no page data leaves your machine. The same code runs
against hosted providers; the invariants live in the code, not in the model.

- 461-chunk versioned normative corpus (WCAG 2.2, WCAG-EM, ARIA APG, Brazilian
  law) covering 87 success criteria
- Hybrid retrieval: BM25 + dense + RRF fusion + rerank
- axe-core kept as a **separate** baseline — its findings are never summed
  into the agent's metrics
- 21-case golden dataset with construction-time ground truth, plus a
  hermetic offline evaluation gate for CI
- FastAPI, MCP server (6 tools), Streamlit dashboard, self-contained HTML and
  SARIF 2.1.0 reports

**Live demo:** https://aegis-a11y.streamlit.app

See [`docs/`](docs/) for the full documentation (PT-BR).

## Licença

MIT — veja [LICENSE](LICENSE).
Contribuindo: [CONTRIBUTING.md](CONTRIBUTING.md) ·
Segurança: [SECURITY.md](SECURITY.md) ·
Changelog: [CHANGELOG.md](CHANGELOG.md)
