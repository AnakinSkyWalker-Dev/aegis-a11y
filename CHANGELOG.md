# Changelog

Todas as mudanças relevantes deste projeto são registradas aqui.
O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e
o versionamento segue [Semantic Versioning](https://semver.org/lang/pt-BR/).

## [Não publicado]

### Adicionado

- **CI com ambiente virtual explícito:** os jobs criam `.venv` com
  `uv venv --python 3.12` e instalam com `uv pip install --python
  .venv/bin/python -e ".[dev]"`, em vez de `--system` (que falha no Python
  gerenciado pelo uv); os comandos usam `.venv/bin/...`.
- **Sinais de parada estruturados:** cada abstenção agora carrega um
  `AbstentionCode` (`verification_refuted`, `verification_inconclusive`,
  `low_confidence`, `guardrail_evidence`, `guardrail_normative`, etc.),
  contagem por auditoria (`AuditReport.abstention_counts`) e por rodagem de
  avaliação (`EvalReport.abstention_codes`). O HTML, o dashboard e o MCP
  exibem os motivos agrupados, tornando o recall diagnosticável.
- **Demo pública:** https://aegis-a11y.streamlit.app (Streamlit Community
  Cloud, `dashboard/app.py`, Python 3.12, `requirements.txt`), com link em
  destaque no README, `docs/deploy.md` e no campo Website do repositório.
- **URLs sem esquema:** `store.renext.com.br` vira
  `https://store.renext.com.br/` automaticamente em CLI, API, MCP e dashboard
  (`normalize_url`), preservando caminho e query e rejeitando esquemas não
  HTTP(S). Coberto por `tests/test_utils.py`.

### Corrigido

- **Tipagem de testes e dashboard:** os dois passam no `mypy --strict` e
  entraram no alvo do `Makefile` e no CI (junto com `scripts`). As fixtures
  trocaram `callable` por `Callable[..., ...]`, os `dict`/`list` ganharam
  parâmetros genéricos e o `pytest-asyncio` ficou sem warning
  (`asyncio_default_fixture_loop_scope`).
- **Empacotamento:** o wheel passa a incluir o pacote `evals` e o corpus
  normativo (`aegis/data/corpus.jsonl`). `aegis eval` e o modo offline
  funcionam fora do repositório — validado com o wheel extraído em diretório
  limpo. `PROJECT_ROOT` cai para o diretório atual quando instalado, e
  pipeline, `doctor`, `corpus stats` e dashboard encontram o corpus empacotado.
- **Índice de recuperação:** invalida também quando o conteúdo do corpus muda
  (`chunks_hash` no `meta.json`), não só quando versão ou embedder mudam.
- **Embeddings:** `build_embedder` respeita `AEGIS_EMBEDDING_MODEL` e
  `AEGIS_EMBEDDING_DIM` no Cohere e usa o modelo local padrão no fastembed.
- **`doctor`:** resolve o diretório de browsers do Playwright por SO (ou
  `PLAYWRIGHT_BROWSERS_PATH`), reconhece corpus empacotado e só mostra a dica
  de `aegis corpus build` quando o corpus falta.
- **Conteúdo:** corrige textos corrompidos no corpus jurídico (Lei
  14.133/2021, Lei 8.213/1991, LGPD) e no caso golden `clean_article`;
  arquivos JSONL passam a ser gravados com LF (`newline="\n"`).
- **Dependências:** `uv.lock` ressincronizado (inclui `lxml`).
- **Textos visíveis em pt-BR:** logs do agente, saída da CLI, relatório HTML,
  SARIF, API, MCP e descrições dos modelos passaram a usar acentuação correta
  (ex.: "abstenções", "índice", "critério", "investigação").
- **Smoke tests herméticos:** `smoke_api.py` e `smoke_mcp.py` passaram a usar
  diretório de dados temporário, sem poluir `.aegis/reports` nem o índice real.
- **Repositório:** URLs do projeto apontam para
  `github.com/AnakinSkyWalker-Dev/aegis-a11y`.

## [0.1.0] — 2026-12-30

Primeira versão pública do Aegis A11Y: auditor de acessibilidade web
(WCAG 2.2 AA) com IA verificada em evidência.

### Adicionado

- **Coleta** — crawler Playwright com captura de página inteira e viewport,
  extração de DOM com seletor CSS único, papel e nome acessível, **ordem real
  de foco** (pressionando Tab) e execução do axe-core 4.10.2 com tags
  `WCAG2.2` + `WCAG2.2AA`.
- **Corpus normativo** — 461 chunks versionados (`corpus/corpus.jsonl`),
  cobrindo 87 critérios de sucesso únicos: WCAG 2.2 (normativa, intenção,
  resumo, benefícios), WCAG-EM, ARIA APG e 6 trechos de legislação
  brasileira (Lei 14.133/2021, LBI, Decreto 11.793/2023, Lei 8.213/1991,
  e-MAG 2.2, LGPD).
- **RAG híbrido** — BM25 Okapi em numpy + embeddings densos + fusão RRF +
  rerank do Cohere. Índice persistido e reaproveitado no carregamento
  (sem re-embeder o corpus).
- **Agente LangGraph** — `triage → investigate → verify → decide`, com nó
  `decide` determinístico (guardrails de evidência, de norma e de
  confiança) e abstração calibrada.
- **Guardrails** — `EvidenceGate` (seletor existe, trecho confere com o HTML
  capturado, elemento não está em `aria-hidden`), `NormativeGate`
  (critério existe no corpus) e `sanitize_untrusted_text` com bloco
  `TRUST_BOUNDARY` contra prompt injection.
- **Provider-agnostic** — cliente nativo do Ollama (`/api/chat`, schema JSON,
  `num_ctx`/`num_predict`, `think=false`), cliente compatível com a API
  OpenAI, cliente Anthropic (tool-use para structured output) e backend
  determinístico `FakeLLM` para o CI.
- **Ollama local como padrão** — `AEGIS_LLM_PROVIDER=ollama`, degradação
  honesta quando o modelo não suporta visão (detectada via `/api/show`).
- **Interfaces** — API FastAPI (10 endpoints), servidor MCP com 6 tools,
  dashboard Streamlit, relatório HTML autocontido e SARIF 2.1.0.
- **Avaliação** — conjunto golden de 21 casos sintéticos com ground truth
  por construção, harness de métricas (precision/recall/F1 por critério,
  taxa de falso positivo, alucinação, ECE, custo e latência por página) e
  LLM-as-a-judge de outro fornecedor.
- **Engenharia** — `ruff` + `mypy --strict`, suíte de testes, CI em três
  jobs (qualidade, gate offline hermético, conferência do corpus),
  Dockerfile multi-stage, `docker compose` (ollama + api + dashboard),
  Makefile e documentação completa em `docs/`.

### Corrigido

Bugs reais encontrados executando o pipeline (todos reproduzíveis):

- `HybridRetriever` quebrava com qualquer corpus não-vazio: `np.ndarray`
  usado em condição booleana (`ValueError`).
- `HybridRetriever.load()` re-embedia o corpus inteiro a cada carga, apesar
  de o `embeddings.npy` estar salvo — agora reaproveita a matriz, e descarta
  e re-embede quando a dimensão não bate com o embedder atual.
- `AuditStats` é `frozen=True`: a atribuição de `axe_violations` quebrava no
  caminho principal de toda auditoria e no filtro `include_axe=False` da API.
  O relatório passou a ser reconstruído com `model_copy`.
- `duration_ms` media `time.perf_counter()` (tempo desde o início do
  processo), não a duração da auditoria — a métrica de latência por página
  estava corrompida.
- Rotas da API: `/audits/{id}` era declarada antes de `/audits/{id}.html` e
  `/audits/{id}.sarif`; o parâmetro de caminho casa com ponto, então as duas
  rotas com sufixo devolviam 404.
- `CohereEmbedder` enviava os 461 chunks em uma requisição (limite da API:
  96), lia `embeddings` como lista quando a API devolve
  `{"embeddings": {"float": [...]}}` e não tratava 429 (limite de 100.000
  tokens/minuto da conta trial).
- `ollama` não anexava imagens a modelos de texto: a detecção de visão via
  `/api/show` evita erro 400 e o prompt passa a declarar que **não há**
  captura de tela.
- O LLM-as-a-judge estava implementado mas **nunca ligado** ao harness — o
  parâmetro `--judge` só preenchia um campo do relatório.

### Adicionado (nesta rodada)

- Limites de tamanho na saída estruturada (`maxLength` no schema): o que
  impede um modelo local de gerar 2000 tokens a 1 token/s.
- `AEGIS_OFFLINE`: modo seco da API e do pipeline (backend determinístico,
  sem LLM), com smoke test das interfaces (`scripts/smoke_api.py`).
- `scripts/check_corpus.py` (integridade do corpus versionado, usado no CI) e
  `scripts/smoke_api.py` (API, HTML, SARIF, corpus, métricas).
- `scripts/render_metrics.py`: gera as tabelas de métricas da documentação
  direto do artefato JSON do harness — nenhum número publicado é digitado à
  mão.
- `--ids` no harness, para medir um subconjunto de casos específico.
- Modo offline do gate de avaliação passou a usar limiares **estruturais**
  (zero erro de execução) em vez dos limiares de qualidade — exigir
  precision 0,80 de um backend determinístico seria um gate que nunca passa.
- `Abstention.kind` distingue **abstenção epistêmica** (decisão do agente) de
  **falha técnica** (provider indisponível). Falha técnica vira erro de
  execução e sai das métricas de qualidade — ver [ADR 0005](docs/adr/0005-falha-tecnica-nao-e-abstencao.md).
- Métrica `falhas_tecnicas` no relatório do harness, com limiar 0 no gate.
- Teto de tokens de saída por nó configurável (`AEGIS_LLM_MAX_TOKENS_TRIAGE`,
  `..._INVESTIGATE`, `..._VERIFY`, `..._JUDGE`): provider que impõe teto de
  tokens por requisição rejeita o pedido com 429 **antes** de gerar qualquer
  token.
- Backoff que ** respeita o aviso do provider** ("try again in 4.7s"): rate
  limit é espera, não erro — o cliente não gasta as tentativas enquanto a cota
  não libera.
- `LLMRequestError.code` preserva o `error.code` do provider, o que permite
  distinguir "recusou meu formato" (imagem em modelo de texto) de "recusou a
  geração" (estouro do `maxLength` que o próprio schema exigia).
- **Degradação por estouro de schema:** provider que rejeita a geração por
  `json_validate_failed` (HTTP 400) recebe uma nova chamada **com folga nos
  limites** (o dobro — sem limite nenhum o modelo escreveria até o teto de
  tokens e devolveria JSON truncado), e o texto que vier é truncado no limite
  declarado, com registro no log — em vez de reprovar o caso como falha
  técnica. O texto recusado pelo provider passa a ser preservado, para medir
  o que o modelo realmente escreve. Ver
  [ADR 0006](docs/adr/0006-estouro-de-schema-e-degradacao.md).
- `TruncatingModel`: base dos schemas do agente e do judge, em que texto acima
  do limite é truncado na validação em vez de reprovar a resposta.
- `AEGIS_JUDGE_BATCH_SIZE`: o tamanho do lote do judge virou configuração —
  é um parâmetro de provider (o `qwen3.8-27b` recusa pedidos acima de 900
  tokens de saída, e um lote grande demais gera JSON truncado).
- **Valor vazio no `.env` passa a significar "não configurado".** O `.env`
  local pode ficar com todas as variáveis preenchidas e em branco (o
  checklist do que existe) sem quebrar a validação: um `AEGIS_LLM_PROVIDER=`
  em branco volta a ser `ollama`, e não um erro.
- `mypy_path = "src"`, `pythonpath = ["src"]` e a seção `[tool.pyright]`: o
  type check, os testes e o editor resolvem os imports do `src` **sem**
  depender do pacote estar instalado no interpretador ativo.
- **Artefatos de avaliação versionados** em `evals/results/`: o JSON bruto de
  cada rodagem publicada (Medição 1 hospedada, Medição 2 local, gate offline)
  e o log estruturado da rodada local. Todo número do README e do
  `docs/evals.md` sai desses arquivos via `scripts/render_metrics.py` — e
  agora com a origem versionada no próprio repositório.

### Corrigido (nesta rodada)

- **Nome acessível de `<textarea>` e `<select>`:** o coletor resolvia a
  associação `<label for="...">` **apenas** para `<input>`. Um campo rotulado
  de outro tipo ficava sem nome acessível, a regra de 4.1.2 disparava e o
  agente reportava violação em página **limpa** — um falso positivo fabricado
  pelo próprio coletor, presente em 19 dos 21 casos do conjunto golden.
  Regressão coberta por teste com navegador de verdade
  (`tests/test_dom_accessible_name.py`).
- **Visão em provider de texto:** o cliente compatível com a API OpenAI
  ignorava `AEGIS_LLM_VISION` e anexava a captura de tela a modelos que não
  aceitam imagem (HTTP 400, auditoria inteira perdida). Agora o agente refaz a
  chamada **sem imagem** e declara no prompt que não há captura — a mesma
  degradação honesta do modo local.
- **Recuperação normativa:** o BM25 e os embeddings indexavam apenas
  `chunk.text`, e o texto normativo da WCAG **não contém o id do critério**
  (`(Level AA) Headings and labels describe topic or purpose.`). Uma consulta
  com `2.4.6` não tinha token capaz de casar com o chunk da WCAG 2.4.6, e
  quatro critérios saíam com recall zero. Agora indexa `sc_id + título +
  texto`, com `INDEX_VERSION` invalidando índices gravados com a estratégia
  antiga.
- **Métricas invertidas:** `taxa_de_falso_positivo`, `taxa_de_alucinacao` e
  `ece` são "menor é melhor", mas eram comparadas com `>=` — o gate aprovava
  justamente o resultado ruim.
- **`to_strict_schema`:** o `required` original do Pydantic omite campos com
  valor padrão e sobrescrevia o conjunto recalculado; provedores em modo
  estrito (OpenAI `strict`, Groq) devolviam 400.
- **Dataset golden:** o placeholder `{styles}` não era preenchido em 19 dos 21
  casos, e o caso `synth_duplicate_id` estava rotulado como 4.1.1 (*Parsing*,
  critério removido na WCAG 2.2) em vez de **4.1.2**.
- **Log do servidor MCP** ia para stdout e corrompia o canal JSON-RPC: os
  logs foram para stderr.
- **Schema do judge** e do cliente Ollama: `maxLength` nos campos livres
  limita a geração (sem isso, uma auditoria em modelo local travava por
  ~30 minutos).
- **Estouro de `maxLength` reprovava o caso:** na medição hospedada, o
  `gpt-oss-20b` escreveu 427 caracteres num campo declarado com 400 e o provider
  recusou a geração com HTTP 400 `json_validate_failed`. O caso virava falha
  técnica e saía das métricas de qualidade — a medição mediava o nosso próprio
  limite de schema, não o modelo. O `reasoning` da verificação subiu de 400
  para 600 caracteres (400 era curto demais para a pergunta que o campo
  responde), e o estouro passou a degradar a chamada em vez de reprovar o caso.
- **Backend offline não resolvia as referências do schema:** o sintetizador do
  `FakeLLM` não entendia `$ref`, `anyOf` nem `maxLength`, e devolvia uma string
  no lugar de um objeto. O gate offline falhava em todos os 21 casos — mas
  falhava "de leve": antes do ADR 0005 a falha de parsing virava *abstenção* e o
  gate media zero de recall e aprovava. A separação entre abstensão epistêmica e
  falha técnica transformou o bug escondido em erro de execução visível.
- **Veredito de verificação agora é enum:** o schema enviado ao provider carrega
  o vocabulário válido (`confirmed | refuted | inconclusive`), o provider fica
  limitado aos três vereditos e a validação local não depende de um validador
  extra.
- **`aegis.mcp.server` e `aegis.api.app` eram sombreados:** o pacote reexportava
  um atributo com o mesmo nome do módulo, e o import passava a resolver para o
  objeto — o editor avisava "não foi possível resolver a importação
  `aegis.mcp.server`". A instância do servidor MCP agora se chama `mcp_server`,
  e `aegis.api` não reexporta a instância FastAPI. Um teste percorre o pacote
  inteiro e falha se qualquer submodule voltar sombreado.
- **Índice de embeddings reaproveitado de outro embedder:** a validação do
  índice persistido conferia só a **dimensão** e a versão da estratégia de
  indexação. Dois embedders com a mesma dimensão (1024) produzem vetores em
  espaços vetoriais diferentes — o corpus gravado com o Cohere era comparado
  com a consulta do embedder determinístico, em silêncio e sem log, e a metade
  densa da recuperação virava ruído. O `meta.json` agora grava a **identidade**
  do embedder (provedor, modelo e dimensão) e o índice é descartado quando ela
  não bate. Regressão coberta por
  `tests/test_retrieval.py::test_indice_descarta_vetores_de_outro_embedder`.
