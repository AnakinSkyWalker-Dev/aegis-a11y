# Resultados de avaliação versionados

Estes arquivos são os **artefatos brutos** das rodagens cujo resultado está
publicado no [`README.md`](../../README.md) e em
[`docs/evals.md`](../../docs/evals.md). As tabelas da documentação são geradas a
partir deles, por `scripts/render_metrics.py` — **nenhum número publicado foi
digitado à mão**.

| Arquivo | Rodagem | Modelo sob teste | Judge | Casos | Erro de execução |
|---|---|---|---|---|---|
| `medicao-1-hospedada.json` | Medição 1 — modo hospedado | `openai/gpt-oss-120b` (Groq) | `qwen/qwen3.8-27b` | 12 | 0 |
| `medicao-2-local.json` | Medição 2 — modo local | `qwen3:8b` (Ollama, CPU) | — | 3 | 0 |
| `gate-offline.json` | Gate hermético (o que o CI roda) | backend determinístico | — | 21 | 0 |
| `medicao-2-local.log` | Log bruto da Medição 2 | `qwen3:8b` (Ollama, CPU) | — | 3 | 0 |

O `.log` é o log estruturado da rodada local, passo a passo: ele mostra que o
nó `verify` **propôs** um achado e que o nó determinístico `decide` **o
reteve** (`verify: 1 achados verificados` → `decide: 0 achados, 1
abstencoes`). É a evidência de que a barreira funciona — e também de que, com
um 8B em CPU, a rodada local termina em 2 abstentions.

Por que versionar o artefato e não só o número: um número de avaliação sem o
JSON que o originou não é verificável. Quem lê o repositório consegue conferir
de onde saiu cada métrica, inclusive o `judge_summary` — que mostra as notas
**dadas** pelo judge, e o motivo de elas não servirem como validação de
qualidade (o judge deu nota máxima em tudo).

## Como reproduzir

```bash
# Medição 1 — modo hospedado
AEGIS_LLM_PROVIDER=openai \
AEGIS_LLM_BASE_URL=https://api.groq.com/openai/v1 \
AEGIS_LLM_MODEL=openai/gpt-oss-120b \
AEGIS_JUDGE_PROVIDER=openai \
AEGIS_JUDGE_BASE_URL=https://api.groq.com/openai/v1 \
AEGIS_JUDGE_MODEL=qwen/qwen3.8-27b \
AEGIS_JUDGE_BATCH_SIZE=3 \
AEGIS_LLM_MAX_TOKENS_JUDGE=900 \
python -m evals.run_eval --suite golden --ids clean_landing,clean_article,\
synth_img_missing_alt,synth_link_generic_purpose,synth_button_empty_name,\
synth_input_placeholder_only,synth_input_missing_label,synth_heading_skip,\
synth_heading_empty,synth_missing_document_lang,synth_positive_tabindex,\
synth_empty_status_region --judge --json .aegis/eval-hosted.json

# Medição 2 — modo local (sem credencial)
AEGIS_LLM_PROVIDER=ollama \
AEGIS_LLM_BASE_URL=http://localhost:11434 \
AEGIS_LLM_MODEL=qwen3:8b \
AEGIS_EMBEDDING_PROVIDER=hash \
AEGIS_RERANKER_PROVIDER=none \
python -m evals.run_eval --suite golden --ids clean_landing,\
synth_img_missing_alt,synth_link_generic_purpose --json .aegis/eval-local.json

# Gate hermético (o que o CI roda)
python -m evals.run_eval --suite golden --offline --fail-on-regression \
    --json .aegis/eval-offline.json
```

Depois de regerar o artefato, a documentação é atualizada com:

```bash
python scripts/render_metrics.py .aegis/eval-hosted.json \
    --com-criterios --inject docs/evals.md --between MEDICAO-1
python scripts/render_metrics.py .aegis/eval-local.json \
    --com-criterios --inject docs/evals.md --between MEDICAO-2
```

## Limites declarados

- **Subconjuntos, não a suíte completa.** A Medição 1 cobre 12 dos 21 casos e a
  Medição 2 cobre 3. O motivo (cota diária do provider hospedado e custo de
  inferência em CPU) está em [`docs/evals.md`](../../docs/evals.md).
- **Rodagem única por ponto**, com `temperature=0`.
- **O judge não foi validado de forma independente** — ver a limitação 5 em
  [`docs/evals.md`](../../docs/evals.md).
