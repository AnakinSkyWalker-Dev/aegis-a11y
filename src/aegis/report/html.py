"""Relatorio HTML autocontido.

O relatorio e a "prova" do projeto: ele mostra, achado por achado, a evidencia
que sustenta a afirmacao. Um relatorio de acessibilidade que so diz "viola o
2.4.4" nao serve para ninguem - o que serve e mostrar o link, o HTML, a captura
e o trecho da norma.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from aegis.models import AuditReport

TEMPLATE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Relatório de acessibilidade - {{ report.url }}</title>
<style>
  :root {
    --bg: #0f1115; --panel: #171a21; --panel-2: #1e222b; --text: #e7e9ee;
    --muted: #9aa3b2; --line: #2a2f3a; --accent: #7cc4ff; --ok: #6ee7a8;
    --warn: #ffd166; --err: #ff8a8a; --critical: #ff6b6b;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text);
         font: 15px/1.6 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
  .wrap { max-width: 1080px; margin: 0 auto; padding: 32px 20px 80px; }
  h1 { font-size: 24px; margin: 0 0 4px; }
  h2 { font-size: 18px; margin: 36px 0 12px; border-bottom: 1px solid var(--line); padding-bottom: 8px; }
  h3 { font-size: 15px; margin: 0 0 6px; }
  a { color: var(--accent); }
  .meta { color: var(--muted); font-size: 13px; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin: 22px 0; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; }
  .card .n { font-size: 26px; font-weight: 650; }
  .card .l { color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
  .finding { background: var(--panel); border: 1px solid var(--line); border-left-width: 4px;
             border-radius: 10px; padding: 16px 18px; margin-bottom: 14px; }
  .finding.critical { border-left-color: var(--critical); }
  .finding.serious  { border-left-color: var(--err); }
  .finding.moderate { border-left-color: var(--warn); }
  .finding.minor    { border-left-color: var(--muted); }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px;
           border: 1px solid var(--line); background: var(--panel-2); color: var(--muted); margin-right: 6px; }
  .badge.ok { color: var(--ok); border-color: #24402f; }
  .badge.src { color: var(--accent); border-color: #24384d; }
  pre { background: #0b0d12; border: 1px solid var(--line); border-radius: 8px; padding: 12px;
        overflow-x: auto; font-size: 12.5px; white-space: pre-wrap; word-break: break-word; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  @media (max-width: 760px) { .grid2 { grid-template-columns: 1fr; } }
  img { max-width: 100%; border: 1px solid var(--line); border-radius: 8px; }
  .kv { color: var(--muted); font-size: 13px; margin: 4px 0; }
  .kv b { color: var(--text); font-weight: 600; }
  .quote { border-left: 3px solid var(--accent); padding-left: 12px; color: var(--muted); font-size: 13.5px; }
  .empty { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 18px; }
  table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); }
  th { color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; }
  footer { margin-top: 48px; color: var(--muted); font-size: 12px; border-top: 1px solid var(--line); padding-top: 14px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>Relatório de acessibilidade</h1>
  <div class="meta">
    <a href="{{ report.url }}">{{ report.title or report.url }}</a><br>
    {{ report.url }} &middot; {{ report.created_at.strftime('%d/%m/%Y %H:%M UTC') }}
    &middot; {{ '%.2f'|format(report.duration_ms/1000) }}s
  </div>

  <div class="cards">
    <div class="card"><div class="n">{{ report.findings|length }}</div><div class="l">Achados</div></div>
    <div class="card"><div class="n">{{ report.stats.axe_violations }}</div><div class="l">axe-core</div></div>
    <div class="card"><div class="n">{{ report.stats.findings_reported }}</div><div class="l">Do agente</div></div>
    <div class="card"><div class="n">{{ report.stats.abstentions }}</div><div class="l">Abstenções</div></div>
    <div class="card"><div class="n">{{ report.stats.refutations }}</div><div class="l">Refutados</div></div>
    <div class="card"><div class="n">${{ '%.4f'|format(report.stats.cost_usd) }}</div><div class="l">Custo</div></div>
    <div class="card"><div class="n">{{ report.stats.llm_calls }}</div><div class="l">Chamadas LLM</div></div>
    <div class="card"><div class="n">{{ report.stats.candidates_triaged }}</div><div class="l">Candidatos</div></div>
  </div>

  <h2>Achados</h2>
  {% if not report.findings %}
    <div class="empty">Nenhum achado confirmado nesta página. Isso <b>não</b> significa conformidade:
    a auditoria cobre o que a automação e o agente conseguem observar, e a avaliação
    manual da WCAG-EM continua sendo necessária para certificar conformidade.</div>
  {% else %}
    {% for finding in report.findings %}
    <div class="finding {{ finding.severity }}">
      <h3>{{ finding.summary }}</h3>
      <div>
        <span class="badge">WCAG {{ finding.sc_id }} &middot; {{ finding.level }}</span>
        <span class="badge">{{ finding.severity }}</span>
        <span class="badge src">{{ 'axe-core' if finding.source == 'axe' else 'agente' }}</span>
        {% if finding.verified %}<span class="badge ok">verificado</span>{% endif %}
      </div>
      <p>{{ finding.detail }}</p>
      {% if finding.impact %}<p class="kv"><b>Impacto:</b> {{ finding.impact }}</p>{% endif %}
      <p class="kv"><b>Correção:</b> {{ finding.remediation }}</p>
      {% if finding.code_fix %}
      <pre><code>{{ finding.code_fix }}</code></pre>
      {% endif %}
      {% if finding.legal_note %}
      <p class="quote"><b>Enquadramento legal:</b> {{ finding.legal_note }}</p>
      {% endif %}

      <div class="grid2">
        <div>
          <p class="kv"><b>Evidência</b></p>
          {% for evidence in finding.evidence %}
          <p class="kv">Seletor: <code>{{ evidence.selector }}</code></p>
          <pre><code>{{ evidence.html_excerpt }}</code></pre>
          {% endfor %}
        </div>
        <div>
          <p class="kv"><b>Norma</b></p>
          {% for ref in finding.normative_refs %}
          <p class="kv">
            {{ ref.source }}{% if ref.sc_id %} &middot; SC {{ ref.sc_id }}{% endif %}
            {% if ref.url %} &middot; <a href="{{ ref.url }}">fonte</a>{% endif %}
          </p>
          <div class="quote">{{ ref.excerpt }}</div>
          {% endfor %}
        </div>
      </div>
    </div>
    {% endfor %}
  {% endif %}

  {% if report.abstentions %}
  <h2>Abstenções <span class="badge">{{ report.abstentions|length }}</span></h2>
  <p class="meta">Casos em que o agente identificou um possível problema mas <b>não</b> publicou achado
     por falta de evidência suficiente. A lista existe para deixar a decisão auditável.
     Falhas técnicas do provider aparecem separadas: não são decisão do agente.</p>
  <p class="meta">Sinais de parada:
     {% for code, count in report.abstention_counts.items() %}{{ code }} ({{ count }}){% if not loop.last %} | {% endif %}{% endfor %}</p>
  <table>
    <thead><tr><th>Tipo</th><th>Sinal</th><th>Critérios</th><th>Motivo</th><th>Confiança</th></tr></thead>
    <tbody>
      {% for abstention in report.abstentions %}
      <tr>
        <td>{{ 'falha técnica' if abstention.kind == 'technical' else 'abstenção' }}</td>
        <td><code>{{ abstention.code.value if abstention.code else '-' }}</code></td>
        <td>{{ abstention.sc_candidates|join(', ') }}</td>
        <td>{{ abstention.reason }}</td>
        <td>{{ '%.2f'|format(abstention.confidence) }}</td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
  {% endif %}

  {% if report.coverage.criteria_evaluated %}
  <h2>Cobertura</h2>
  <table>
    <thead><tr><th>Critério</th><th>Achados</th></tr></thead>
    <tbody>
      {% for sc_id, count in report.coverage.criteria_detected.items() %}
      <tr><td>{{ sc_id }}</td><td>{{ count }}</td></tr>
      {% endfor %}
    </tbody>
  </table>
  {% endif %}

  <footer>
    Gerado pelo <b>Aegis A11Y</b> &middot; auditoria assistida por IA com verificação em evidência.
    Relatório exige revisão humana antes de ser usado como base de decisão.
  </footer>
</div>
</body>
</html>
"""


def _environment() -> Environment:
    """Ambiente Jinja com escape automatico (XSS no relatorio)."""
    return Environment(
        autoescape=select_autoescape(default_for_string=True, default=True),
        undefined=StrictUndefined,
    )


def render_html_report(report: AuditReport, *, output: Path | None = None) -> str:
    """Renderiza o relatorio em HTML (e opcionalmente salva em disco)."""
    html = _environment().from_string(TEMPLATE).render(report=report)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(html, encoding="utf-8")
    return html
