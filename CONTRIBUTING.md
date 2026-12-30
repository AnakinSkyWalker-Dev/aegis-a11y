# Contribuindo com o Aegis A11Y

Obrigado por querer contribuir. Este projeto é um **auditor de acessibilidade
web** e o valor dele depende inteiramente de ele ser confiável: um achado
falso é pior do que um achado ausente, porque o time de design vai deixar de
confiar no resultado.

## O que tornamos sacred

Três invariantes sustentam o projeto. Qualquer alteração precisa preservá-los:

1. **Ancoragem** — nenhum achado sai sem um seletor CSS, um recorte de tela e
   um trecho normativo literal. Se não dá para apontar *onde* e *com qual
   texto da norma*, não é achado: é abstensão.
2. **Verificação cética** — todo achado passa por um nó que tenta **refutá-lo**.
   Um achado que não sobrevive à refutação não é publicado.
3. **Abstração calibrada** — abaixo do limiar de confiança, o sistema **abstém**
   e diz que abstém. Abstenção é uma resposta válida, não uma falha.

## Como contribuir

```bash
git clone <url-do-repo> && cd aegis-a11y
make install          # uv pip install -e ".[dev]"
make lint typecheck test
```

Antes de abrir um PR:

| Checagem | Comando | Por quê |
|---|---|---|
| Estilo | `make lint` | ruff, sem exceções |
| Tipos | `make typecheck` | `mypy --strict`, sem `# type: ignore` como atalho |
| Testes | `make test` | suíte precisa passar |
| Gate offline | `make eval` | pipeline inteiro roda sem rede e sem credencial |
| Corpus | `make corpus-check` | o corpus versionado precisa continuar íntegro |
| Conjunto golden | `make dataset-check` | as páginas de controle precisam estar limpas de verdade — senão a métrica de falso positivo mede o dataset, e não o agente |

## Regras de conteúdo

- **Código, docstrings e comentários em português do Brasil**, sem acentos
  forçados (o padrão do projeto). Textos voltados ao usuário final também.
- **Log sempre via structlog** (`aegis.logging.get_logger`). `print` só em
  `scripts/` (são CLIs de diagnóstico) e em `evals/`.
- **Commits no padrão Conventional Commits**: `feat:`, `fix:`, `docs:`,
  `refactor:`, `test:`, `build:`, `ci:`, `perf:`, `chore:`.
- Sem credencial no git. `.env` é ignorado; `.env.example` é versionado.

## Como adicionar um critério de sucesso

1. Garanta que o critério está no corpus (`corpus/corpus.jsonl`) e que o
   `NormativeGate` o reconhece — sem isso, o agente **abstém** por norma
   desconhecida.
2. Escreva a regra determinística em `src/aegis/agent/candidates.py` e a
   unidade de teste correspondente.
3. Acrescente um caso sintético em `evals/datasets/golden/synthetic.jsonl` com
   o ground truth explícito.
4. Meça: `make eval-live` e registre o resultado em `docs/evals.md`.

## Como mexer no corpus

O corpus é versionado de propósito: sem ele, o agente não consegue citar a
norma e o pipeline não roda offline. Se a W3C mudar o documento, rode
`make corpus` e abra um PR **separado** do PR de codigo — assim o diff da
norma fica visivel.

## Pull request

- Descreva o problema antes da solucao.
- Se o PR muda o comportamento do agente, inclua o antes/depois das metricas.
- Um PR por vez. PRs grandes demais atrasam revisao e passam despercebidos.

## Reportando problemas

Seguranca: veja `SECURITY.md` (nao abra issue publica).
Bug de auditoria (achado falso, achado perdido, crash): issue normal, com a
URL ou o HTML minimo que reproduz o problema.
