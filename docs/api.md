# API HTTP

Servidor FastAPI. `aegis serve --host 0.0.0.0 --port 8000` sobe a API;
`http://localhost:8000/docs` traz o Swagger UI.

## Endpoints

| Método | Rota | O que faz |
|---|---|---|
| `GET` | `/health` | estado do serviço, modelo em uso, contadores |
| `GET` | `/info` | configuração (provider, modelos, corpus, guardrails) |
| `POST` | `/audit` | audita uma URL e devolve o relatório completo |
| `GET` | `/audits` | lista os relatórios salvos |
| `GET` | `/audits/{id}` | recupera um relatório |
| `GET` | `/audits/{id}.html` | relatório HTML autocontido |
| `GET` | `/audits/{id}.sarif` | relatório SARIF 2.1.0 |
| `GET` | `/corpus/search` | busca no corpus normativo |
| `GET` | `/metrics` | métricas no formato Prometheus |
| `GET` | `/` | identificação do serviço |

## `POST /audit`

```json
{
  "url": "https://exemplo.com",
  "include_axe": true,
  "save": true
}
```

| Campo | Padrão | Efeito |
|---|---|---|
| `url` | — | endereço a auditar (obrigatório) |
| `include_axe` | `true` | inclui os achados determinísticos do axe-core |
| `save` | `true` | persiste o relatório para consulta posterior |

A resposta é o `AuditReport`:

```json
{
  "id": "audit_...",
  "url": "https://exemplo.com",
  "title": "Exemplo",
  "created_at": "2026-12-29T15:00:00Z",
  "duration_ms": 182000,
  "findings": [
    {
      "id": "finding_...",
      "sc_id": "2.4.4",
      "sc_title": "Link Purpose (In Context)",
      "severity": "serious",
      "verified": true,
      "confidence": 0.86,
      "summary": "O link 'clique aqui' nao descreve o destino.",
      "impact": "...",
      "remediation": "...",
      "code_fix": "<a href=\"/planos\">Ver planos</a>",
      "evidence": {
        "source_url": "https://exemplo.com",
        "selector": "main > p:nth-child(3) > a",
        "html_excerpt": "<a href=\"/planos\">clique aqui</a>",
        "text_excerpt": "clique aqui",
        "screenshot_path": ".aegis/artifacts/....png",
        "screenshot_box": {"x": 120, "y": 340, "width": 90, "height": 18}
      },
      "normative_refs": [
        {
          "source": "WCAG 2.2",
          "sc_id": "2.4.4",
          "title": "Link Purpose (In Context)",
          "excerpt": "O proposito de cada link pode ser determinado do texto do link...",
          "url": "https://www.w3.org/TR/WCAG22/#link-purpose-in-context"
        }
      ],
      "source": "agent"
    }
  ],
  "abstentions": [
    {
      "candidate_id": "cand_...",
      "sc_candidates": ["1.1.1"],
      "reason": "Confianca 0.51 abaixo do limiar 0.72 - abstido.",
      "confidence": 0.51
    }
  ],
  "coverage": {
    "criteria_evaluated": ["1.1.1", "2.4.4"],
    "criteria_detected": {"2.4.4": 1},
    "criteria_zero_coverage": ["2.4.3"]
  },
  "stats": {
    "duration_ms": 182000,
    "llm_calls": 9,
    "tokens_in": 14210,
    "tokens_out": 980,
    "cost_usd": 0.0,
    "candidates_triaged": 14,
    "candidates_investigated": 6,
    "findings_reported": 1,
    "abstentions": 5,
    "refutations": 1,
    "axe_violations": 7
  }
}
```

> `abstentions` não é campo opcional: é parte do contrato. Um relatório que
> mostra o que **não** foi possível afirmar tem mais valor operacional do que
> um relatório que só lista problemas.

## `GET /corpus/search`

```
GET /corpus/search?q=proposito+do+link&top_k=5
```

Devolve os trechos normativos recuperados, com fonte, critério e trecho
literal — o mesmo material que alimenta o prompt do agente.

## `GET /metrics`

Exposição no formato Prometheus: contadores de auditorias, achados,
abstenções, chamadas de LLM e custo acumulado.

## Erros

| Situação | Resposta |
|---|---|
| URL inacessível / timeout | `502` com o motivo |
| Recurso inexistente | `404` |
| Corpo inválido | `422` (validação Pydantic) |

A auditoria é **síncrona e bloqueante**: com modelo local em CPU, uma
auditoria pode levar minutos. Para produção, chame por worker assíncrono.

## Segurança da API

- **Não há autenticação embutida.** A API escuta em `127.0.0.1` por padrão.
  Expor em rede exige um proxy com autenticação — o Aegis é a ferramenta de
  dentro da rede.
- A chave do LLM vive no processo; nunca aparece em resposta nem em log.
- `GET /metrics` é público: não exponha a porta 8000 sem proxy.

## Servidor MCP

`aegis mcp` sobe o servidor MCP (stdio) com seis tools:

| Tool | O que faz |
|---|---|
| `buscar_norma` | busca no corpus normativo |
| `listar_criterios` | lista os critérios de sucesso cobertos |
| `auditar_url` | audita uma URL |
| `auditar_html` | audita um HTML fornecido |
| `verificar_criterio` | verifica um critério específico contra um trecho |
| `resumir_relatorio` | resume um relatório |

É o modo de uso para agentes de código: um editor que fala MCP consegue
auditar a página que está na tela.
