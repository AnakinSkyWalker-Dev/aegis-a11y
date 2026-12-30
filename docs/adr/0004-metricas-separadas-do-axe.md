# ADR 0004 — Métricas do agente separadas do axe-core

**Status:** aceito · **Data:** 2026-12-29

## Contexto

O axe-core é o detector determinístico de acessibilidade mais usado do
mundo. Medido pela Deque em 13.000+ páginas: ele encontra **57,38%** dos
problemas reais (294.958 issues), sobe para **80,39%** com testes
guiados, e a tabela por critério mostra a lacuna com clareza:

| Critério | Issues | Detectado pelo axe |
|---|---|---|
| 4.1.2 Name, Role, Value | 48.287 | parcial |
| 2.4.3 Focus Order | 9.553 | **0%** |
| 4.1.3 Status Messages | 1.337 | parcial |
| 2.4.4 Link Purpose | 1.376 | parcial |
| 2.4.6 Headings and Labels | 1.228 | parcial |
| 3.3.1 Error Identification | 668 | parcial |

O risco óbvio: somar o que o axe já achou com o que o agente achou e
publicar "94% de cobertura" seria **inflar o resultado**. O eixo é a mesma
linha do gráfico.

## Decisão

As duas fontes são **medidas separadamente** e nunca somadas:

- `axe_sc_ids` — o que o axe-core detectou (determinístico);
- `agent_sc_ids` — o que o agente detectou;
- as métricas do agente (`precision`, `recall`, F1, taxa de falso positivo,
  alucinação, ECE) são calculadas **só** sobre `agent_sc_ids`;
- o relatório expõe `stats.axe_violations` e `stats.findings_reported` como
  campos distintos, com `Finding.source` = `"axe"` ou `"agent"`.

As 14 regras determinísticas de `candidates.py` foram escritas para **cobrir
os critérios que o axe não cobre** (2.4.3, 2.4.4, 2.4.6, 3.3.1, 4.1.3) e
não para duplicar o que ele já pega.

## Consequências

**Boas.** O número do agente é honesto: se ele só encontra o que o axe não
acha, o recall é baixo — e isso é verdade, não marketing. A comparação
entre as duas colunas mostra exatamente onde o LLM agrega valor.

**Ruins.** O recall absoluto do agente contra o ground truth completo é
limitado pelo que o axe já resolve. Um relatório que diz "12 problemas" pode
significar "12 que o axe não viu" — a documentação precisa deixar isso
explícito, e deixa.

**Neutras.** O ground truth do conjunto golden é anotado por construção
(inclusive o que o axe acha), então as duas colunas podem ser comparadas
caso a caso.

## Alternativas descartadas

- **Somar axe + agente em um número único:** infla o resultado e confunde
  quem lê.
- **Usar só o axe:** não é IA, e não cobre 2.4.3, 2.4.4 nem 4.1.3 — os
  critérios que os agentes de IA precisam começar a olhar.
- **Usar só o agente:** perderia a exatidão determinística que o axe já
  entrega de graça.
