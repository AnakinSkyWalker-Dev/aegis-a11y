# Dados: corpus normativo e conjunto golden

## 1. Corpus normativo (`corpus/corpus.jsonl`)

**461 chunks**, versionados no repositório, cobrindo **87 critérios de sucesso
únicos**. Construído por `aegis corpus build` a partir das fontes oficiais.

| Fonte | Chunks | O que é |
|---|---|---|
| WCAG 2.2 (normativa) | 99 | texto de cada critério de sucesso |
| WCAG 2.2 (intenção) | 99 | "o que este critério quer dizer" |
| WCAG 2.2 (resumo) | 86 | resumo por critério |
| WCAG 2.2 (benefícios) | 83 | quem ganha com a conformidade |
| WCAG-EM (metodologia) | 40 | como um avaliador humano testaria |
| ARIA APG (técnica) | 10 | padrões de widget |
| Legislação brasileira | 6 | obrigação legal aplicável |

### Por que o corpus é versionado

1. **O agente precisa citar a norma.** Um trecho que não está no corpus não
   pode ser citado — e sem citação não há achado (`NormativeGate`).
2. **O CI precisa ser hermético.** Sem o corpus no repo, o gate de avaliação
   depende da W3C estar no ar e do provedor de embeddings ter cota.
3. **Reprodutibilidade.** Um número de avaliação só significa alguma coisa se
   o corpus contra o qual ele foi medido é o mesmo.

O CI confere a integridade do corpus a cada execução
(`scripts/check_corpus.py --min-chunks 400 --min-sc 80`) e falha se algum
critério obrigatório sumir.

### Procedência e limites

- O texto vem de `https://www.w3.org/TR/WCAG22/`, das páginas *Understanding*
  do WCAG 2.2, do WCAG-EM, do ARIA APG e das páginas oficiais do Planalto
  (leis brasileiras).
- O corpus é uma **coleta automatizada**, não uma revisão editorial. Serve
  como base de recuperação; a redação final do achado é do agente.
- **O corpus envelhece.** Confira a data da última sincronização antes de
  usar como referência normativa atual.
- Os trechos de lei brasileira são os dispositivos citados no
  `src/aegis/rag/corpus.py` — incluindo a Lei 14.133/2021 (art. 41, VI), a
  Lei 13.146/2015 (LBI, art. 63), o Decreto 11.793/2023, a Lei 8.213/1991
  (art. 93), o e-MAG 2.2 e a LGPD.

### O que **não** está no corpus

- O Decreto 11.140/2022 (cooperação educacional) **não** aparece: não trata
  de acessibilidade e sua citação seria erro.
- Jurisprudência (CNJ, STJ): fora do escopo do corpus. O enquadramento legal
  do agente é indicativo e sempre ancorado nos 6 trechos versionados.

## 2. Conjunto golden (`evals/datasets/golden/synthetic.jsonl`)

**21 casos sintéticos** com *ground truth por construção* — o HTML é escrito
para violar exatamente um critério, e o esperado é anotado à mão. São casos
**sintéticos, não páginas reais**: isso dá controle do rótulo, mas não mede
generalização para páginas do mundo real. A limitação está registrada em
`docs/evals.md`.

Cobertura por critério (pares caso→critério; um caso pode violar mais de um):

| Critério | Casos |
|---|---|
| 4.1.2 (Name, Role, Value) | 7 |
| 1.1.1 (Non-text Content) | 5 |
| 2.4.4 (Link Purpose In Context) | 4 |
| 1.3.1 (Info and Relationships) | 4 |
| 3.3.2 (Labels or Instructions) | 4 |
| 2.4.6 (Headings and Labels) | 3 |
| 2.4.3 (Focus Order) | 2 |
| 3.1.1 (Language of Page) | 1 |
| 4.1.3 (Status Messages) | 1 |
| — (páginas limpas, sem violação) | 2 |

### Correções aplicadas ao conjunto

O gerador (`evals/dataset.py`) tem *ground truth por construção*: a lista de
injeções é o ground truth, e cada injeção declara os critérios que viola. Duas
correções nesse caminho mudaram o conjunto durante a avaliação de 2026-12-29:

- **`{styles}` não preenchido.** O placeholder de estilo ficava literal no
  `<head>` de 19 dos 21 casos — a página renderizada não era a pretendida.
- **`synth_duplicate_id` rotulado como 4.1.1.** A WCAG 2.2 removeu o 4.1.1
  (*Parsing*); com id duplicado o que se quebra é o nome acessível do campo,
  ou seja, **4.1.2** (*Name, Role, Value*). O rótulo foi corrigido.

Ambas as correções foram aplicadas ao dataset **antes** da medição final
publicada em [`evals.md`](evals.md).

### Formato de um caso

```json
{
  "id": "synth_img_missing_alt",
  "url": "https://synthetic.local/synth_img_missing_alt",
  "page_html": "<!DOCTYPE html>...",
  "expected_sc_ids": ["1.1.1"],
  "expected_violation": true,
  "notes": "img sem alt, dentro de main"
}
```

### Limites do dataset

- **Sintético**: não cobre páginas reais com javascript, SPAs, frames ou
  conteúdo dinâmico.
- **Um caso por violação**: não mede violações simultâneas nem a priorização
  quando a página tem dezenas de problemas.
- **21 casos** é amostra pequena: a margem de erro nas métricas é grande.
  As métricas por critério com 1 ou 2 casos são indicativas, não conclusivas.

O que falta para um conjunto sério: páginas reais anotadas por especialista
(manual WCAG-EM), com estratificação por tipo de site. É o próximo passo
natural do projeto — e está anotado como issue de roadmap.
