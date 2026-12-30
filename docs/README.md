# Documentação do Aegis A11Y

**Demo online:** https://aegis-a11y.streamlit.app

| Documento | O que responde |
|---|---|
| [architecture.md](architecture.md) | como o sistema funciona e por que cada peça existe |
| [evals.md](evals.md) | como o agente é medido e o que foi medido |
| [evals/results/](../evals/results/) | o artefato JSON bruto de cada rodagem publicada |
| [data.md](data.md) | de onde vem o corpus e o conjunto golden (e seus limites) |
| [api.md](api.md) | endpoints HTTP e tools do servidor MCP |
| [security.md](security.md) | modelo de ameaça do agente (prompt injection, alucinação, SSRF) |
| [deploy.md](deploy.md) | local, Docker, providers hospedados, checklist de publicação |
| [adr/](adr/) | decisões estruturais e o porque de cada uma |

Decisões registradas:

| ADR | Decisão |
|---|---|
| [0001](adr/0001-ollama-local-como-padrao.md) | provider-agnostic, com Ollama local como padrão |
| [0002](adr/0002-guardrails-deterministicos.md) | o LLM não decide sozinho: guardrails determinísticos no `decide` |
| [0003](adr/0003-corpus-versionado.md) | corpus normativo versionado no repositório |
| [0004](adr/0004-metricas-separadas-do-axe.md) | métricas do agente medidas separada do axe-core |
| [0005](adr/0005-falha-tecnica-nao-e-abstencao.md) | falha técnica do provider não é abstensão epistêmica |
| [0006](adr/0006-estouro-de-schema-e-degradacao.md) | estouro de limite do schema degrada a chamada, não reprova o caso |

Política de segurança e canais de reporte: [`SECURITY.md`](../SECURITY.md) ·
Como contribuir: [`CONTRIBUTING.md`](../CONTRIBUTING.md)
