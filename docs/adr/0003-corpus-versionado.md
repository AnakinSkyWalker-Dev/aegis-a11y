# ADR 0003 — Corpus normativo versionado no repositório

**Status:** aceito · **Data:** 2026-12-29

## Contexto

O agente precisa **citar a norma** para afirmar qualquer coisa: um achado
sem trecho normativo é opinião. O `NormativeGate` recusa achados cujo
critério de sucesso não esteja no corpus — é a regra que impede o modelo de
inventar um critério (e, por extensão, uma lei).

O corpus foi montado por coleta automatizada das fontes oficiais (WCAG 2.2,
WCAG-EM, ARIA APG e legislação brasileira): **461 chunks, 87 critérios de
sucesso únicos**.

A escolha era: versionar ou construir em tempo de execução?

## Decisão

**Versionar** `corpus/corpus.jsonl` no repositório (581 KB).

O pipeline procura o corpus nesta ordem:

1. `.aegis/corpus/corpus.jsonl` — construído localmente (`aegis corpus build`);
2. `corpus/corpus.jsonl` — **versionado no repo**;
3. download das fontes da W3C — só quando nenhum dos dois existe.

O CI confere a integridade a cada execução
(`scripts/check_corpus.py --min-chunks 400 --min-sc 80`).

## Consequências

**Boas.** O CI roda **hermético**: sem rede e sem cota de API. O índice de
embeddings é reconstruído a partir do corpus versionado, então um número de
avaliação significa alguma coisa — ele foi medido contra um corpus
identificável. O projeto clona e roda sem depender de a W3C estar no ar.

**Ruins.** O corpus envelhece: se a W3C publicar uma revisão, o repo fica
atrasado até alguém rodar `make corpus`. O CI não detecta a defasagem sozinho
— apenas garante que o corpus **empacotado** continua íntegro. Um sync
periódico é trabalho de manutenção, e isso precisa ser dicho em vez de
escondido.

**Neutras.** 581 KB no repositório é irrelevante. O custo real é a
revisibilidade: quem audita um achado consegue abrir o chunk exato.

## Alternativas descartadas

- **Construir em tempo de execução:** CI dependente de rede e de cota de
  embeddings; números de avaliação irreproduzíveis.
- **Guardar no Postgres:** dispersão do estado e dependência de infra para
  algo que é texto imutável.
