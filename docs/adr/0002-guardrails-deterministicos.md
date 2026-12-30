# ADR 0002 — O LLM não decide sozinho: guardrails determinísticos no nó `decide`

**Status:** aceito · **Data:** 2026-12-29

## Contexto

A literatura mede o problema com clareza: agentes de IA em acessibilidade
falham em 57,4% das páginas (avaliadores com navegador) ou 42,6% (sistemas
multi-agente), com melhor F1 de 0,70. A alucinação de achado fica entre 15%
(GPT-4o) e 50% (GPT-3.5); a verificação por cadeia de pensamento praticamente
elimina a alucinação (SAC'25). E, quando um modelo pequeno valida o
resultado de um grande, a verificação cai para 34% (GPT-4o mini) e 30%
(Gemini) — **verificar com modelo fraco não funciona**.

O ponto de acordo: o problema do agente não é o modelo, é a **falta de
ancoragem**. Um achado sem evidência verificável é ruído, e ruído em
acessibilidade custa caro — o time de design para de confiar no relatório.

## Decisão

O grafo tem quatro nós, e **o último não chama LLM**:

```
triage ──► investigate ──► verify ──► decide
 (LLM)      (LLM+norma)     (LLM)      (DETERMINÍSTICO)
```

- **`verify`** existe para **refutar** o achado, não para confirmá-lo. O
  prompt é explicitamente enviesado: "se você consegue encontrar uma razão
  concreta para duvidar do achado, prefira 'refuted' ou 'inconclusive'".
- **`decide`** é a barreira determinística entre a opinião do modelo e o
  relatório. Aplica três filtros:
  1. **`EvidenceGate`** — o seletor existe na página capturada; o trecho
     citado bate com o HTML capturado; o elemento não está em `aria-hidden`.
  2. **`NormativeGate`** — o critério de sucesso existe no corpus.
  3. **limiar de confiança** (`AEGIS_CONFIDENCE_MIN`, 0,72) — abaixo disso,
     o agente **abstém** e registra o motivo.

A **abstração é uma resposta válida**, não uma falha: sai no relatório com
o motivo, para que a pessoa saiba o que o sistema *não* conseguiu afirmar.

## Consequências

**Boas.** O relatório é reproduzível e rastreável: cada achado aponta um
seletor, um recorte e um trecho literal da norma. Trocar o modelo **não**
muda o contrato de saída — o `decide` é o mesmo. Um modelo local fraco
herda a disciplina porque a disciplina não está no modelo.

**Ruins.** Recall menor que um agente sem abstração: o sistema **perde**
achados duvidosos de propósito. É uma escolha explícita — o literature de
remediação automática mostra que 49,26% de correção automática ainda não é
confiável o bastante para alguém aplicar sem revisão.

**Neutras.** A verificação por LLM custa uma chamada por achado proposto —
com modelo local em CPU, é a maior fatia da latência. A mitigação é
`num_predict` por nó e `max_candidates` (12 por página).

## Alternativas descartadas

- **Deixar o LLM decidir tudo (um nó só):** é o padrão dos agentes que
  falham em 57% das páginas.
- **Verificar com um modelo menor:** medido em 34%/30% de acerto — pior que
  não verificar.
- **Confiar em auto-consistência (maioria de amostras):** multiplica o custo
  por token sem dar a âncora determinística que falta.
