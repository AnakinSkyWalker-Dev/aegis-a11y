# Avaliação

Este documento explica **como** o Aegis é medido e **o que** foi medido. Todo
número aqui foi obtido executando o harness deste repositório — nenhum é
estimado.

```bash
make eval          # gate offline (hermético: sem rede, sem credencial)
make eval-live     # suite golden com o LLM real
```

## O que é medido, e o que não é

O Aegis tem **duas fontes** de achado, e elas nunca são somadas:

| Fonte | Como é medida | Papel |
|---|---|---|
| `axe-core` | determinística, 4.10.2, tags `WCAG2.2` + `WCAG2.2AA` | baseline de referência |
| agente | LLM + guardrails | o que este projeto afirma |

As métricas do agente (`precision`, `recall`, F1, falso positivo, alucinação,
ECE) são calculadas **só** sobre o que o agente produziu. Somar os dois
inflaria o resultado — ver [ADR 0004](adr/0004-metricas-separadas-do-axe.md).

## O conjunto golden

21 casos sintéticos com *ground truth por construção* (o HTML é escrito para
violar exatamente o que se espera). Cobertura por critério (pares
caso→critério): 4.1.2 (7), 1.1.1 (5), 2.4.4 (4), 1.3.1 (4), 3.3.2 (4),
2.4.6 (3), 2.4.3 (2), 3.1.1 (1), 4.1.3 (1) — 19 casos com violação e 2 páginas
limpas (controle de falso positivo).

Limites (importantes, e detalhados em [`data.md`](data.md)): casos
sintéticos, 21 amostras, um caso por violação, sem violações simultâneas nem
páginas reais com JavaScript.

## As métricas

| Métrica | O que responde | Limiar do gate |
|---|---|---|
| `precision_por_criterio` | dos critérios reportados, quantos eram esperados? | ≥ 0,80 |
| `recall_por_criterio` | dos critérios esperados, quantos foram reportados? | ≥ 0,60 |
| `recall_por_caso` | dos casos com violação, quantos tiveram algum acerto? | — |
| `taxa_de_falso_positivo` | dos casos limpos, quantos geraram achado? | ≤ 0,15 |
| `taxa_de_abstencao` | quantas vezes o sistema se recusou a reportar? | — |
| `taxa_de_alucinacao` | dos achados, quantos citam HTML inexistente? | ≤ 0,05 |
| `falhas_tecnicas` | quantas vezes o provider falhou no meio da auditoria? | 0 |
| `ece` | a confiança declarada bate com o acerto real? | — |
| `custo_por_pagina_usd` | quanto custou auditar uma página | — |
| `latencia_media_ms` | quanto tempo levou auditar uma página | — |
| `chamadas_llm_por_pagina` | quantas chamadas o agente fez por página | — |
| `erros_de_execucao` | quantos casos quebraram | 0 |

**Precisão por critério e recall por caso medem coisas diferentes.** A
precisão por critério é estrita: um achado de 4.1.2 numa página cujo ground
truth lista 3.3.2 conta como falso positivo, mesmo que 4.1.2 esteja
tecnicamente correto no caso. O recall por caso pergunta apenas "o critério
esperado apareceu?". As duas colunas juntas dão a leitura honesta.

## Dois modos

### `live` — LLM real

Mede o sistema como ele é usado. É o número que interessa.

### `offline` — backend determinístico

`FakeLLM` substitui o modelo: sem rede, sem credencial, sem token. O que o
gate offline garante é **estrutura** — o grafo inteiro executa, os guardrails
respondem, o relatório é gerado, nada quebra. Ele **não** diz nada sobre
qualidade: exigir `precision ≥ 0,80` de um backend que não sabe o que é
acessibilidade seria um gate que nunca passa — ou pior, um gate que passa
porque foi desligado. Por isso o modo offline usa limiares estruturais
apenas (`erros_de_execucao = 0`).

## Resultados medidos

Rodagens executadas neste repositório entre **2026-12-29** (modo hospedado) e
**2026-12-30** (modo local e gate hermético). Todo número abaixo vem do
artefato JSON que o próprio harness gravou — nenhum foi digitado à mão
(`scripts/render_metrics.py` gera estas tabelas a partir do artefato). O
JSON bruto de cada rodagem está **versionado** em
[`evals/results/`](../evals/results/), para que qualquer número publicado
tenha a sua origem verificável no próprio repositório.

| Rodagem | Modelo sob teste | Casos | Judge | O que responde |
|---|---|---|---|---|
| **1** | `openai/gpt-oss-120b` (Groq) | 12 | `qwen/qwen3.8-27b` | o modo hospedado, com o código final |
| **2** | `qwen3:8b` (Ollama local, CPU) | 3 | — | o modo local, ponta a ponta |
| — | `gemini-2.5-flash` | 21 | `openai/gpt-oss-120b` | rodada anterior (código antigo), referência |
| — | `openai/gpt-oss-20b` (Groq) | 21 | — | rodada **abortada**: cota diária do provider |

### Por que a Rodagem 1 tem 12 casos, e não 21

A cota do provider hospedado é de **100 requisições por modelo por dia**. As
rodagens anteriores (inclusive as que serviram para achar e corrigir os bugs
deste documento) consumiram a cota do `openai/gpt-oss-20b` — o log da rodada
abortada mostra `RPD: Limit 100, Used 100`. Trocar de modelo não resolve
sozinho: cada modelo tem cota própria, e a suíte inteira consome mais que os
41 pedidos que restavam no `gpt-oss-120b`.

A Rodagem 1 roda, então, um **subconjunto de 12 casos** que cobre os **9
critérios de sucesso** do conjunto golden e inclui as **duas páginas de
controle** — as que medem falso positivo, que é a métrica mais sensível do
conjunto. O limite é declarado: as métricas por critério são de 12 casos, não
de 21. A Rodagem 2 (modo local) usa o subconjunto de 3 casos, por causa do
custo de inferência em CPU.

Nada aqui é "o conjunto completo": são subconjuntos, com o motivo e o tamanho
declarados.

### Medição 1 — modo hospedado (12 casos)

<!-- MEDICAO-1:INICIO -->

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

| Critério | Precision | Recall | F1 | Casos |
|---|---|---|---|---|
| 1.1.1 Non-text Content | 1,00 | 1,00 | **1,00** | 1 |
| 2.4.4 Link Purpose (In Context) | 1,00 | 1,00 | **1,00** | 1 |
| 3.3.2 Labels or Instructions | 1,00 | 1,00 | **1,00** | 2 |
| 4.1.2 Name, Role, Value | 1,00 | 0,50 | 0,67 | 2 |
| 1.3.1 Info and Relationships | 0,00 | 0,00 | 0,00 | 2 |
| 2.4.3 Focus Order | 0,00 | 0,00 | 0,00 | 1 |
| 2.4.6 Headings and Labels | 0,00 | 0,00 | 0,00 | 2 |
| 3.1.1 Language of Page | 0,00 | 0,00 | 0,00 | 1 |
| 4.1.3 Status Messages | 0,00 | 0,00 | 0,00 | 1 |

<!-- MEDICAO-1:FIM -->

### Medição 2 — modo local (Ollama `qwen3:8b`, CPU-only)

Esta rodada roda **sem nenhuma credencial**: o provider é o Ollama local
(`qwen3:8b`), o embedder é o determinístico local e o reranker fica inerte —
a mesma degradação que o projeto usa quando falta chave (ver
[arquitetura](architecture.md)). O índice é descartado e reconstruído quando a
identidade do embedder gravado não confere com a do embedder em uso (foi o que
aconteceu nesta rodada, ver a terceira armadilha abaixo), então a parte densa
da recuperação usa os vetores do embedder atual.

O custo é o tempo: em CPU, a ~1,3 token/s (medido em
[`architecture.md`](architecture.md)), **uma página leva minutos**. É por isso
que a Rodagem 2 é um subconjunto de 3 casos (uma página limpa e duas com
violação) e não a suíte inteira. O log bruto da rodada está versionado em
[`evals/results/medicao-2-local.log`](../evals/results/medicao-2-local.log).

<!-- MEDICAO-2:INICIO -->

Modelo sob teste: `qwen3:8b`. Casos: **3** (3 avaliados, 0 erro de execução). Tempo total: **2153,1 s**, Abstenção: **2 de 2 decisões**. Alucinação: **0 de 0 achados**. Casos limpos no controle: **1**. Casos com violação: **2**.

| Métrica | Valor | Limiar | Estado |
|---|---|---|---|
| Precision por critério | 0,00 | ≥ 0,80 | abaixo |
| Recall por critério | 0,00 | ≥ 0,60 | abaixo |
| F1 por critério | 0,00 | - | - |
| Recall por caso | 0,00 | - | - |
| Taxa de falso positivo | 0,00 | ≤ 0,15 | **OK** |
| Taxa de abstenção | 1,00 | - | - |
| Taxa de alucinação | 0,00 | ≤ 0,05 | **OK** |
| Falhas técnicas do provider | 0,0 | ≥ 0,00 | **OK** |
| ECE | 0,00 | - | - |
| Custo por página (US$) | US$ 0,0000 | - | - |
| Latência por página | 717,1 s | - | - |
| Chamadas de LLM por página | 2,0 | - | - |

| Critério | Precision | Recall | F1 | Casos |
|---|---|---|---|---|
| 1.1.1 Non-text Content | 0,00 | 0,00 | 0,00 | 1 |
| 2.4.4 Link Purpose (In Context) | 0,00 | 0,00 | 0,00 | 1 |

<!-- MEDICAO-2:FIM -->

**O que a rodada local mostra.** Zero achado, zero falso positivo, zero
alucinação — e **duas abstentions em duas decisões**. O modelo local de 8B
chegou ao fim da auditoria nos dois casos com violação e o nó determinístico
`decide` **não liberou nada** para o relatório. O log da rodada registra
`verify: 1 achados verificados` e, logo depois, `decide: 0 achados, 1
abstencoes`: o modelo propôs, a barreira recusou.

Duas leituras, e as duas precisam ser ditas:

1. **O contrato de abstração funcionou.** Nada falso foi reportado, e a recusa
   foi rotulada como `epistemic` — não como erro. As **0 falhas técnicas**
   provam que não foi o provider quem caiu: houve 2,0 chamadas de LLM por
   página, com resposta.
2. **O recall é 0,00 — o modo local, como está, não entrega achado.** Com um
   8B em CPU a evidência não sustentou a conclusão, e o sistema preferiu não
   afirmar. O `precision` aparece como 0,00 por convenção do harness
   (0 verdadeiros sobre 0 previstos: `tp=0`, `fp=0`, divisão protegida que
   devolve 0), e **não** porque o sistema tenha afirmado algo errado.

A conclusão honesta: **o modo local é o padrão do projeto por privacidade e
custo zero, mas quem precisa de achado usa provider hospedado** — ou um modelo
local maior, com GPU. O que muda entre os dois modos não é a invariante: é a
capacidade do modelo de sustentar uma conclusão, e o `decide` é exatamente o
lugar onde essa diferença aparece.

### O que a recuperação mudou: o antes e o depois

Os quatro critérios sem detecção não eram um problema do modelo. A recuperação
falhava:

```
consulta "2.4.6 cabecalho vazio rotulo descritivo titulos e rotulos"
  -> hits: [(None, 0.031), (None, 0.030), (None, 0.030), (None, 0.029), (None, 0.016)]
  -> o chunk da WCAG 2.4.6 NAO estava no top-5
```

A causa: o BM25 indexava **apenas `chunk.text`**, e o texto normativo da WCAG
é curto e **não contém o id do critério**:

> `(Level AA) Headings and labels describe topic or purpose.`

A query do agente carrega o id (`" ".join(candidate.suspected_sc_ids)`), mas
esse id vivia num campo separado do chunk — logo, não havia token capaz de
casar. O recuperador denso ainda encontrava 2.4.4 e 4.1.3 por semelhança
semântica, mas não os quatro de texto curto e genérico.

**O fix** (`src/aegis/rag/index.py`): indexar `sc_id + título + texto`, tanto
no BM25 quanto nos embeddings, e versionar a estratégia (`INDEX_VERSION`)
para que um índice gravado com a estratégia antiga seja descartado em vez de
reaproveitado.

Depois do fix, o mesmo teste passa a trazer o chunk:

```
2.4.3 -> posicoes [1, 2, 3]     3.1.1 -> posicoes [1, 2, 3, 4]
2.4.6 -> posicoes [1, 4]        4.1.3 -> posicao [2]
```

Esse antes/depois está medido **no nível da recuperação** (o teste
`tests/test_retrieval.py` fixa as posições). O mesmo A/B no nível da suíte
inteira — mesmo modelo, mesmo dataset, mudando só o índice — **não chegou a ser
publicado**: a cota diária de tokens do provider hospedado (200.000/dia no
modelo de 27B, cota já consumida pelas rodagens anteriores) acabou no meio da
execução. Publicar um número de suíte obtido com um modelo diferente do resto
da comparação seria exatamente o tipo de comparação enganosa que este
documento existe para evitar.

### A armadilha que a medição revelou: falha técnica não é abstenção

Uma rodada intermediária (a que virou `.aegis/eval-final.json`) mediu recall
0,23, taxa de abstenção 0,79 e alucinação 0,00 — e a alucinação "perfeita"
era o sintoma, não a glória. O limite free-tier do Gemini (500 requisições por
dia) estourou no meio da suite; o provider passou a devolver HTTP 429; a
chamada do modelo falhava; e o harness registrava a falha como se fosse uma
decisão do agente.

O número de alucinação era "impecável" porque quase nada foi auditado.

A correção está no modelo de dados: `Abstention.kind` distingue
`epistemic` (o agente decidiu não reportar) de `technical` (o provider
falhou). Falha técnica vira **erro de execução** — o caso sai das métricas de
qualidade e o gate falha, em vez de virar uma taxa de abstenção inflada. A
decisão está registrada em [ADR 0005](adr/0005-falha-tecnica-nao-e-abstencao.md).

O que a lição ensina: **um número de qualidade que depende da cota do
provider não é medição**. E um relatório que parece prudente justamente
quando o sistema está quebrado é o pior tipo de relatório.

### O bug que o ADR 0005 revelou

A separação entre abstensão e falha técnica expôs um bug que estava
**escondido há semanas**: o backend offline (`FakeLLM`) não resolvia as
referências `$ref` do schema, nem os `anyOf` dos campos opcionais, nem o
`maxLength` das strings. Ele devolvia uma **string** no lugar de um objeto — e
o payload não validava.

O gate offline (hermético) falhava em **todos os 21 casos**. Só que, antes do
ADR 0005, essa falha de parsing virava *abstenção*: o gate media zero de
recall, taxa de abstenção 1,00 e **aprovava**. O bug existia, o gate mentia
sobre ele, e ninguém notou — porque a métrica estava contaminada por uma
classe de erro que a métrica não sabia separar.

Depois do ADR 0005, o mesmo caso virou **erro de execução** — e o gate passou a
reprovar, apontando o backend. Correção: o sintetizador resolve `$ref`,
`anyOf`, `enum` e respeita `maxLength`. O veredito da verificação também
virou enum, para que o vocabulário válido (`confirmed | refuted | inconclusive`)
esteja **no schema enviado ao provider** — o provider fica limitado aos três
vereditos, e não a um validador do lado do cliente.

A lição vale para o método: **um gate que só mede qualidade pode esconder
falhas de infraestrutura**. O gate só encontrou o bug porque passou a contar
erro de execução como erro.

### A segunda armadilha: o nosso próprio limite de schema

Na mesma rodagem hospedada, o provider (Groq, `openai/gpt-oss-20b`) recusou uma
geração com HTTP 400 `json_validate_failed`:

```
'/reasoning' does not validate with /properties/reasoning/maxLength:
maxLength: got 427, want 400
```

O modelo escreveu uma justificativa de 427 caracteres num campo que o **nosso
schema** declarava com 400. A justificativa estava correta; o que reprovou foi
o limite que nós escrevemos. O caso virou falha técnica e saiu das métricas de
qualidade — ou seja, a medição passava a medir o `maxLength`, não o modelo.

A correção ([ADR 0006](adr/0006-estouro-de-schema-e-degradacao.md)) repete a
chamada **com folga nos limites** quando o provider recusa por esse motivo (o
dobro, mantendo o limite — sem limite nenhum o modelo escreveria até o teto de
tokens e devolveria JSON truncado, trocando uma recusa por outra), e trunca no
limite declarado o texto que vier (com registro no log). O `error.code` do
provider foi preservado em `LLMRequestError` para distinguir "recusou meu
formato" (imagem em modelo de texto) de "recusou a geração", e o texto recusado
pelo provider passa a ser guardado — foi ele que mostrou que o modelo escreve
427 caracteres, e não 400.

O limite do `reasoning` subiu de 400 para 600 caracteres: 400 era curto demais
para a pergunta que o campo responde ("por que o achado se sustenta ou não"),
e curto demais era justamente onde o modelo esbarrou.

Duas leituras para quem vai ler um número de avaliação:

1. **quem aplica a constraint é o provider, e isso varia.** O Ollama usa o
   schema como gramática e respeita o limite; o Groq o aplica como constraint
   estrita e reprova a geração. O mesmo schema se comporta diferente em
   providers diferentes.
2. **um limite de saída é uma decisão de projeto, não um detalhe neutro.**
   Se o limite for curto demais, ele vira taxa de reprovação e distorce a
   medição. Vale medir o quanto o modelo realmente escreve antes de fixar o
   limite — foi o que o log revelou aqui.

### A terceira armadilha: o índice gravado era de outro embedder

A primeira Medição 2 (modo local) foi a primeira rodagem em que o embedder
**não era** o mesmo que tinha gravado o índice em disco. O pipeline rodou com
o embedder determinístico (`hash`), mas o índice tinha sido gravado dias antes
com o Cohere — **mesma dimensão (1024), espaço vetorial diferente**.

A validação de "este índice ainda serve?" conferia a **dimensão** e a versão
da estratégia de indexação. Duas dimensões iguais não dizem nada sobre a
origem dos vetores: a consulta passou a ser comparada contra um corpus de
outro provedor, e a metade densa da recuperação virou ruído — **em silêncio,
sem erro e sem log**. A parte do BM25 (que carrega o id do critério no texto
indexado) continuava funcionando, o que mascarou o problema.

A correção grava a **identidade do embedder** (provedor + modelo + dimensão)
no `meta.json` do índice e descarta os embeddings gravados quando ela não
bate. O teste
`tests/test_retrieval.py::test_indice_descarta_vetores_de_outro_embedder`
fixa o comportamento, e a Medição 2 publicada foi refeita com o índice
reconstruído pelo embedder em uso.

A lição: **"a mesma dimensão" não é "o mesmo vetor"**. Um cache validado por
uma propriedade insuficiente não é um cache validado — é um cache que devolve
a resposta errada com a confiança certa. É a mesma classe de erro do
[ADR 0005](adr/0005-falha-tecnica-nao-e-abstencao.md), vista do outro lado: o
sistema precisa poder dizer "não sei" até sobre o próprio cache.

### O gate offline (hermético)

21 casos, backend determinístico, sem rede e sem credencial: **108,2 s** de
execução do harness (**126,9 s** de relógio, contando a subida do
interpretador), **0 erro de execução**, saída do gate com código 0. O
artefato está versionado em
[`evals/results/gate-offline.json`](../evals/results/gate-offline.json).

O número subiu em relação à medição inicial porque o backend offline passou a
resolver de verdade o schema (`$ref`, `anyOf`, `enum`, `maxLength`): antes ele
devolvia uma string onde o grafo esperava um objeto, e o pipeline encerrava
antes de fazer o trabalho real. O gate ficou mais lento **porque passou a
exercitar o caminho inteiro**.

### Sobre o judge

O judge roda em **outro modelo** do sistema sob teste — `qwen/qwen3.8-27b`
contra `openai/gpt-oss-120b` na Rodagem 1. Modelo diferente, mas **mesmo
fornecedor** (Groq): a independência de fornecedor, que a literatura recomenda,
não foi obtida nestas rodagens, e isso está registrado como limitação.

Isso merece ser dito com clareza: **um judge que aprova tudo não tem poder
discriminativo**. As notas são indicativas e **não** devem ser lidas como
validação de qualidade. Para o judge discriminating, é preciso um prompt que
force contraste (por exemplo, apresentar um achado propositalmente fraco
como âncora) ou um rubric com notas ancoradas em exemplos.

O judge também revelou um bug real do schema: o `required` original do
Pydantic omite campos com valor padrão, e provedores em modo estrito
(OpenAI `strict`, Groq) exigem **todos** os campos — o `to_strict_schema`
agora recalcula o `required` a partir das `properties`.

O tamanho do lote do judge é configuração (`AEGIS_JUDGE_BATCH_SIZE`), porque
é um parâmetro do provider: o `qwen3.8-27b` recusa pedidos acima de 900
tokens de saída, e um lote grande demais faz a geração ser truncada no meio
do JSON.


### Como reproduzir

As rodagens sao o proprio harness — nenhum script alem do `evals.run_eval`:

```bash
# Medição 1 — modo hospedado (12 casos, gpt-oss-120b + judge qwen3.8-27b)
AEGIS_LLM_PROVIDER=openai \
AEGIS_LLM_BASE_URL=https://api.groq.com/openai/v1 \
AEGIS_LLM_MODEL=openai/gpt-oss-120b \
AEGIS_LLM_API_KEY=$GROQ_API_KEY \
AEGIS_JUDGE_PROVIDER=openai \
AEGIS_JUDGE_BASE_URL=https://api.groq.com/openai/v1 \
AEGIS_JUDGE_MODEL=qwen/qwen3.8-27b \
AEGIS_JUDGE_API_KEY=$GROQ_API_KEY \
AEGIS_JUDGE_BATCH_SIZE=3 \
AEGIS_LLM_MAX_TOKENS_JUDGE=900 \
python -m evals.run_eval --suite golden --ids clean_landing,clean_article,\
synth_img_missing_alt,synth_link_generic_purpose,synth_button_empty_name,\
synth_input_placeholder_only,synth_input_missing_label,synth_heading_skip,\
synth_heading_empty,synth_missing_document_lang,synth_positive_tabindex,\
synth_empty_status_region --judge --json .aegis/eval-hosted.json

# Medição 2 — modo local (Ollama, sem credencial)
AEGIS_LLM_PROVIDER=ollama \
AEGIS_LLM_BASE_URL=http://localhost:11434 \
AEGIS_LLM_MODEL=qwen3:8b \
AEGIS_EMBEDDING_PROVIDER=hash \
AEGIS_RERANKER_PROVIDER=none \
python -m evals.run_eval --suite golden --ids clean_landing,\
synth_img_missing_alt,synth_link_generic_purpose --json .aegis/eval-local.json

# Gate hermético (o que o CI roda)
python -m evals.run_eval --suite golden --offline --fail-on-regression
```

O artefato JSON e a fonte de todos os numeros publicados: as tabelas acima
saem dele via `scripts/render_metrics.py`, sem digitar nada a mao. As copias
versionadas das rodagens ficam em [`evals/results/`](../evals/results/), com o
passo a passo de reproducao.

## Limites da medição

1. **Amostra pequena.** 12 casos na Rodagem 1 e 3 na Rodagem 2 (de um conjunto
   golden de 21); por critério, a maioria tem 1 a 3 casos de suporte. As
   métricas por critério são indicativas.
2. **Ground truth estreito.** Os casos listam o critério *principal* violado.
   Casos reais podem violar vários — o agente que reporta 4.1.2 junto de 1.1.1
   está tecnicamente correto e ainda assim conta como "extra" na métrica
   estrita.
3. **Página sintética.** Não mede SPA, JavaScript, frames nem conteúdo
   dinâmico.
4. **Sem especialista.** O ground truth foi escrito pelo autor do projeto, não
   por auditor WCAG-EM independente.
5. **O judge não foi validado de forma independente.** Pior: nesta rodada ele
   deu **nota máxima (5/5/5/5) nos 5 achados** — é o caso limite do judge que
   aprova tudo, sem poder discriminativo. Os comentários justificam *por que*
   cada achado está certo (e são bons), mas a nota em si não separa quality de
   mediocridade. As notas são indicativas.
6. **O número depende do modelo.** As rodagens publicadas usam
   `openai/gpt-oss-120b` (Groq) como sistema sob teste e `qwen/qwen3.8-27b`
   como judge — **mesmo fornecedor**, o que a literatura não recomenda. Uma
   rodada anterior, com `gemini-2.5-flash` e o código **antes** das correções
   de coletor e de recuperação, mediu recall 0,61, precision 0,61, falso
   positivo 0,00 e alucinação 0,00 — números melhores em alguns critérios, com
   o coletor produzindo um falso 4.1.2 em 19 dos 21 casos. **Não serve de
   comparação válida** (modelo e código diferentes ao mesmo tempo), mas mostra
   que o comportamento qualitativo — zero alucinação, zero falso positivo em
   página limpa — se manteve entre modelos.
7. **Rodagem única por ponto.** Cada número vem de uma execução com
   `temperature=0`. A literatura registra variação mesmo assim; repetir por
   seed é o próximo passo.
8. **A cota do provider é parte do resultado.** A suíte completa não rodou por
   limite de requisições do fornecedor (100/dia por modelo), não por
   limitação do agente — e o subconjunto publicado é menor que o conjunto
   golden por esse motivo.
9. **A Rodagem 2 mediu o modo local, e ele não entregou achado.** Recall 0,00,
   com 2 abstentions em 2 decisões e 0 falhas técnicas: o modelo local de 8B
   chegou ao fim da auditoria e a barreira determinística reteve o resultado.
   O número é honesto, e é o oposto do que um relatório de marketing
   esconderia — mas significa que, no hardware de referência, o modo local
   serve para desenvolver e auditar com supervisão, não para entregar
   achado automaticamente.
10. **O `precision` é degenerado quando não há achado.** Com `tp=0` e `fp=0`
    a divisão protegida do harness devolve 0,00. Lê-lo como "afirmou errado"
    seria errar o número: o que houve foi não afirmar.

## O que seria a avaliação séria

- **Páginas reais anotadas por especialista**, estratificadas por tipo de site,
  com violações múltiplas por página.
- **Split** entre desenvolvimento e teste (o golden atual serve dos dois).
- **Baseline comparativo** rodando o mesmo conjunto com `axe-core` sozinho, o
  agente sozinho e os dois juntos — a tabela de cobertura de gaps é o
  argumento do projeto.
- **Repetição por seed** para medir a variância (a literatura registra que
  mesmo a `temperature=0` produz variação entre execuções).
