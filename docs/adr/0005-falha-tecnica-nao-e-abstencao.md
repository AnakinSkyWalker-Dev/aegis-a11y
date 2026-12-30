# ADR 0005 — Falha técnica não é abstensão epistêmica

**Status:** aceito · **Data:** 2026-12-29

## Contexto

O Aegis mede uma coisa e meia no mesmo campo: *o que o agente decidiu reportar*
e *o que o agente decidiu não reportar*. A segunda é a **abstração** — o
mecanismo que dá credibilidade ao sistema, porque "não achei" e "não quis
afirmar" são coisas diferentes.

Durante a medição de 2026-12-29, o limite free-tier do Gemini (500 requisições
por dia) estourou no meio da suite. O que o harness mediu foi:

| Métrica | Valor medido | Leitura |
|---|---|---|
| Recall por critério | 0,23 | caiu de 0,61 |
| Taxa de abstenção | 0,79 (33 de 42 decisões) | disparou de 0,15 |
| Chamadas de LLM por página | 2,8 | caiu de 4,6 |
| Alucinação | 0,00 (0 de 9 achados) | "impressionante" |

O número de alucinação era "perfeito" porque o sistema quase não produziu
achado nenhum: o provider estava devolvendo HTTP 429, a chamada falhava, e o
agente registrava a falha como se fosse uma decisão sua.

O problema é conceitual, não cosmético. **Abstração é uma decisão do agente;
falha de provider é uma falha de infraestrutura.** Misturar as duas:

- infla a taxa de abstenção com decisões que o agente nunca tomou;
- derruba o recall por um motivo que não tem nada a ver com o modelo;
- e produz um relatório que parece "conservador" justamente quando o sistema
  estava quebrado — o pior sinal possível para quem lê.

## Decisão

Abstenção passa a ter **tipo**, e o harness trata os tipos de forma diferente:

| Tipo | Origem | Conta para | Efeito no caso |
|---|---|---|---|
| `epistemic` | o agente viu a evidência e decidiu não reportar | taxa de abstenção | medição válida |
| `technical` | o provider falhou (timeout, 429, schema inválido) | métrica `falhas_tecnicas` | **erro de execução** |

Consequências no código:

- `Abstention.kind` (`"epistemic" | "technical"`), com `"epistemic"` como
  padrão — o modelo continua compatível com relatórios antigos;
- `AuditStats.technical_failures` conta as falhas de provider;
- no harness, um caso com falha técnica **sai das métricas de qualidade** e
  entra em `erros_de_execucao` — porque um caso que não rodou não tem recall
  para medir;
- o gate de avaliação falha com `falhas_tecnicas > 0`, nos dois modos
  (live e offline);
- o relatório HTML distingue as duas na tabela de absenções.

O provider continua sendo medido por custo e latência: um caso que falhou por
429 consumiu tokens e segundos, e isso aparece no `custo_por_pagina_usd` e no
`latencia_media_ms`.

## Consequências

**Boas.** Uma cota estourada aparece como **erro**, com nome e motivo, em vez
de virar "o agente foi prudente". O número de qualidade passa a medir o
agente. E a falha do provider deixa de ser invisível: ela vira o que é — uma
falha de infraestrutura.

**Ruins.** Uma suite que roda com 429 em duas páginas **não tem medição de
qualidade** — é preciso remedir. Isso custa tempo (e cota), mas é o custo de
medir honestamente: antes, o resultado errado era publicado como se fosse
bons.

**Neutras.** A separação não muda o comportamento do agente em execução
normal: com o provider de pé, `technical_failures` é zero e a taxa de
abstenção é a de sempre.

## Alternativas descartadas

- **Contar falha técnica como abstração:** é o bug original. Um relatório de
  qualidade que depende da cota do provider não é medição, é telemetria de
  rede vestida de métrica.
- **Descartar a suite inteira quando há 429:** joga fora informação válida (os
  casos que rodaram) e força uma nova rodada completa por causa de uma cota.
- **Repetir o caso até o provider responder:** mascara a indisponibilidade e
  transforma o tempo de medição em uma função da sorte.
- **Não medir nada quando o provider falha:** perde-se a informação de que a
  falha existe — que é exatamente o que o relatório precisa dizer.
