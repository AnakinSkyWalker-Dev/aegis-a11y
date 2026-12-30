# Política de Segurança

## Escopo

O Aegis processa **páginas de terceiros** e **documentos normativos**. Ele
também roda código que veio da página auditada (HTML, atributos, texto). Isso
torna a superfície de ataque real, e a política abaixo diz o que fazer em
cada caso.

| Situação | O que fazer |
|---|---|
| Vulnerabilidade no Aegis | Reporte pelo canal privado (abaixo) |
| Prompt injection que passa pelo agente | **É bug de segurança.** Reporte |
| Achado falso de acessibilidade | Issue normal (não é segurança) |
| Dados sensíveis expostos no relatório | Reporte pelo canal privado |

## Como reportar

Use **GitHub Security Advisories** ("Report a vulnerability") neste repositório.
Se o repositório não aceitar advisories, abra uma issue privada com o titulo
`[seguranca]` e marque apenas o mantenedor.

Inclua sempre:

- passos para reproduzir;
- o que um atacante ganha;
- uma sugestão de correção, se tiver.

**Não** abra issue pública para uma vulnerabilidade ainda não corrigida.

## Prazo de resposta

| Fase | Prazo |
|---|---|
| Confirmação do recebimento | 3 dias úteis |
| Avaliação inicial | 7 dias |
| Correção ou plano | 15 dias |

## O que já é tratado por desenho

O projeto tem defesas explícitas; estas são as garantias que você pode
cobrar:

- **Conteúdo da página é dado não confiável.** Todo texto que vem do HTML
  auditado passa por `sanitize_untrusted_text` e o prompt carrega um bloco
  `TRUST_BOUNDARY` que proíbe obedecer a instruções encontradas na página.
- **Nenhum achado sem evidência.** O `EvidenceGate` confere que o seletor
  existe na página capturada, que o trecho citado bate com o HTML e que o
  elemento não está em `aria-hidden`.
- **Nenhuma afirmação sem norma.** O `NormativeGate` recusa um achado cujo
  critério de sucesso não existe no corpus.
- **Credencial nunca no repositório.** `.env` é ignorado pelo git; `.env.example`
  só tem nomes de variável.
- **A API não expõe a chave.** As chaves ficam no processo, nunca em resposta
  ou log.

## O que **não** é garantido

- O Aegis **não** é um substituto de auditoria manual com especialista. Ele
  é uma triagem com evidência verificável.
- O modelo local (Ollama) **não** é confiável para decisão final: por isso
  existe o nó de verificação e os guardrails determinísticos.
- O corpus é versionado, mas **pode envelhecer**. Confira a data da última
  sincronização antes de usar como referência normativa atual.
