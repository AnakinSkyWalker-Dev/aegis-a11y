# ADR 0006 — Estouro de limite do schema é degradação, não falha técnica

**Status:** aceito · **Data:** 2026-12-29

## Contexto

O Aegis pede saída estruturada ao LLM: cada nó do grafo tem um schema Pydantic
que vira JSON Schema estrito (`strict: true`). O schema carrega limites de
tamanho (`maxLength`) por um motivo **operacional** — em modelo local, a 1 token/s
em CPU, um campo sem limite é a diferença entre 30 segundos e 30 minutos por
chamada.

O que ninguém previu: alguns providers aplicam esse limite de forma **estrita**,
como constraint do gerador, e **rejeitam a geração inteira** quando o modelo passa
alguns caracteres do limite. Na medição hospedada de 2026-12-29 (Groq,
`openai/gpt-oss-20b`) isso aconteceu na verificação:

```
HTTP 400 — json_validate_failed
'/reasoning' does not validate with /properties/reasoning/maxLength:
maxLength: got 427, want 400
```

Ou seja: o modelo escreveu uma justificativa de 427 caracteres num campo
declarado com 400. Não havia nada errado com a justificativa — ela estava
correta, e o caso tinha achado para reportar. O que reprovou foi o **nosso
próprio limite**, um detalhe do cliente.

O efeito no harness era o pior possível: a falha entrava como `technical`,
o caso saía das métricas de qualidade e virava **erro de execução**. Em outras
palavras, a medição passava a medir o `maxLength` que nós escrevemos, e não o
modelo.

Isso é a mesma classe de problema do ADR 0005, com uma diferença importante:
aqui **a gente causou a falha**. Um 429 é a cota do provider; um `maxLength`
estourado é o contrato do nosso cliente.

## Decisão

O limite de schema passa a ser **degradação**, não reprovação. Três mudanças,
combinadas:

**1. Repetição com folga.** Quando o provider recusa a geração por
`json_validate_failed` (HTTP 400 com esse código), a chamada é repetida com os
limites **relaxados** (o dobro). O provider deixa de ter o que reprovar, e o
modelo devolve a mesma informação. O primeiro pedido continua limitado — o
limite continua valendo como *forma*; ele só deixa de ser um *abismo*.

**2. Truncagem em vez de reprovação.** Todo texto que ultrapasse o limite
declarado é truncado na validação (no campo, com o limite do schema), não
recusado. A truncagem fica registrada no log (`llm.output_truncated`), então
continua sendo observável: não é silenciosa.

**3. Medir em vez de adivinhar.** O texto recusado pelo provider
(`failed_generation`) passa a ser preservado na exceção, e o agente registra
o tamanho que o modelo **realmente** escreveu em cada campo. É assim que o
limite do `reasoning` foi dimensionado (400 → 600): com o texto real na mão,
o limite deixa de ser palpite.

O status HTTP sozinho não basta para distinguir "recusou meu formato" de
"recusou a geração": por isso `LLMRequestError` passou a preservar o
`error.code` do provider, e a distinção é explícita no código.

A degradação por estouro de schema é **anterior** à degradação por recusa de
imagem (que já existia) e a elas se soma:

| Recusa do provider | Como o agente responde |
|---|---|
| Imagem em modelo de texto (400 sem código) | repete sem imagem e declara no prompt que não há captura |
| Geração acima do `maxLength` (400 `json_validate_failed`) | repete com o dobro dos limites; o texto que vier é truncado |
| 429 / 5xx / timeout | espera e repete (backoff que respeita o aviso do provider) |
| Falha que persistiu | **falha técnica** — sai das métricas de qualidade (ADR 0005) |

## Consequências

**Boas.** O caso deixa de ser reprovado por causa de 27 caracteres a mais. O
`maxLength` continua fazendo o seu trabalho — controlar o tamanho da geração —
mas deixa de ser um modo de falha. E o `reasoning` da verificação subiu de 400
para 600 caracteres: 400 era curto demais para "por que o achado se sustenta ou
não", e o limite era curto demais justamente para a pergunta que ele responde.

**Ruins.** O texto truncado perde o final. Uma justificativa cortada no meio é
pior do que uma justificativa ausente — por isso a truncagem é registrada e
visível no log, e não escondida. Em modelo local, o provider que *não* impõe
o limite é o Ollama (que usa o schema como gramática): a truncagem é o que
protege a validação nesses casos.

**Neutras.** O schema enviado ao provider é o mesmo na quase todas as
chamadas. O custo da degradação (uma chamada extra) só aparece quando o
provider já recusou a primeira.

## Alternativas descartadas

- **Aumentar todos os limites e seguir em frente:** funciona até o próximo
  estouro, e o próximo modelo vai escrever 30% mais que este. Não é uma
  correção, é um adiamento.
- **Remover os limites do schema:** destrói o motivo de os limites existirem —
  em modelo local, sem limite, a chamada deixa de ser viável. E, em provider
  hospedado, sem limite o modelo escreve até o teto de tokens e devolve **JSON
  truncado**, que não valida: trocava-se uma recusa por outra. Foi o que
  aconteceu na primeira versão desta correção, medida na mesma rodagem.
- **Truncar a geração antes de mandar para o provider:** impossível — o
  provider é quem gera o texto.
- **Reprovar o caso (comportamento anterior):** mede o nosso `maxLength` em vez
  do modelo. É o ADR 0005 aplicado ao caso em que a culpa é nossa.
