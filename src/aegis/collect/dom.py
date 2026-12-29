"""Extracao de evidencia semantica do DOM.

O ponto central: o agente precisa de **evidencia estruturada**, nao de HTML
soltO. Este modulo extrai, para cada elemento relevante da pagina:

* seletor CSS unico e estavel
* papel (ARIA), nome acessivel e texto renderizado
* atributos relevantes (``alt``, ``aria-label``, ``lang``, ``type``...)
* caixa delimitadora (para recortar a captura de tela)
* se esta visivel, focavel e dentro de ``aria-hidden``
* ordem real de foco (obtida por pressionar Tab, nao por inferencia no DOM)

A ordem de foco e obtida pressionando Tab de verdade no navegador: e a unica
forma confiavel de avaliar WCAG 2.4.3 (Focus Order) e 2.1.1 (Keyboard).
"""

from __future__ import annotations

from typing import Any

# Candidatos que valem inspecao manual: imagens, controles, links, titulos,
# landmarks, rotulos e qualquer elemento com papel ou tabindex explicito.
_COLLECT_SCRIPT = r"""
() => {
  const CANDIDATE_SELECTOR = [
    'img', 'a[href]', 'button', 'input', 'select', 'textarea',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'label', 'fieldset', 'legend', 'table', 'th', 'caption',
    '[role]', '[tabindex]', '[aria-label]', '[aria-labelledby]',
    '[aria-hidden]', '[aria-describedby]', '[aria-live]', '[aria-invalid]',
    'main', 'nav', 'header', 'footer', 'aside', 'form', 'iframe', 'video', 'audio'
  ].join(',');

  const INTERACTIVE = 'a[href], button, input, select, textarea, [tabindex], [role=button], [role=link], [role=checkbox], [role=radio], [role=tab], [role=menuitem], [role=option], [role=switch], [role=slider], [role=combobox]';

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') return false;
    if (Number(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function uniqueSelector(el) {
    if (el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1) {
      return '#' + CSS.escape(el.id);
    }
    const parts = [];
    let node = el;
    let depth = 0;
    while (node && node.nodeType === 1 && depth < 12) {
      let part = node.tagName.toLowerCase();
      if (node.id && document.querySelectorAll('#' + CSS.escape(node.id)).length === 1) {
        parts.unshift('#' + CSS.escape(node.id));
        break;
      }
      const parent = node.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter((c) => c.tagName === node.tagName);
        if (siblings.length > 1) {
          part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
        }
      }
      parts.unshift(part);
      node = node.parentElement;
      depth += 1;
    }
    return parts.join(' > ');
  }

  function accessibleName(el) {
    const aria = el.getAttribute('aria-label');
    if (aria && aria.trim()) return aria.trim();
    const labelledby = el.getAttribute('aria-labelledby');
    if (labelledby) {
      const parts = labelledby.split(/\s+/).map((id) => {
        const target = document.getElementById(id);
        return target ? (target.innerText || target.textContent || '') : '';
      });
      const joined = parts.join(' ').trim();
      if (joined) return joined;
    }
    if (el.tagName === 'IMG') return (el.getAttribute('alt') || '').trim();
    if (el.tagName === 'INPUT') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (['button', 'submit', 'reset'].includes(type)) return (el.value || '').trim();
    }
    // Rotulo associado: vale para todo elemento "labelable" da spec de
    // acessibilidade (input, select, textarea, meter, output, progress).
    // Sem esta parte, um <textarea> com <label for> ficava sem nome
    // acessivel - e o agente reportava 4.1.2 em pagina limpa.
    const LABELABLE = ['INPUT', 'SELECT', 'TEXTAREA', 'METER', 'OUTPUT', 'PROGRESS'];
    const NO_LABEL_TYPES = ['button', 'submit', 'reset', 'image', 'hidden'];
    const type = (el.getAttribute('type') || '').toLowerCase();
    const labelable = LABELABLE.includes(el.tagName) &&
      !(el.tagName === 'INPUT' && NO_LABEL_TYPES.includes(type));
    if (labelable) {
      if (el.id) {
        const label = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (label) {
          const name = (label.innerText || label.textContent || '').trim();
          if (name) return name;
        }
      }
      const wrapping = el.closest('label');
      if (wrapping) {
        const name = (wrapping.innerText || wrapping.textContent || '').trim();
        if (name) return name;
      }
    }
    return (el.innerText || el.textContent || '').trim();
  }

  const INTERESTING_ATTRS = [
    'alt', 'src', 'href', 'type', 'name', 'id', 'role', 'aria-label',
    'aria-labelledby', 'aria-hidden', 'aria-describedby', 'aria-live',
    'aria-invalid', 'aria-required', 'aria-expanded', 'aria-selected',
    'aria-checked', 'aria-controls', 'lang', 'title', 'placeholder', 'tabindex',
    'target', 'rel', 'disabled', 'required', 'value'
  ];

  const elements = [];
  const seen = new Set();
  document.querySelectorAll(CANDIDATE_SELECTOR).forEach((el, index) => {
    const selector = uniqueSelector(el);
    if (seen.has(selector)) return;
    seen.add(selector);
    const rect = el.getBoundingClientRect();
    const attributes = {};
    INTERESTING_ATTRS.forEach((name) => {
      const value = el.getAttribute(name);
      if (value !== null) attributes[name] = value;
    });
    const focusable = el.matches(INTERACTIVE) && !el.hasAttribute('disabled');
    elements.push({
      index: index,
      selector: selector,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute('role') || '',
      text: (el.innerText || el.textContent || '').trim().slice(0, 400),
      accessible_name: accessibleName(el).slice(0, 300),
      attributes: attributes,
      html: el.outerHTML.slice(0, 1200),
      box: [rect.x + window.scrollX, rect.y + window.scrollY, rect.width, rect.height],
      visible: isVisible(el),
      focusable: focusable,
      aria_hidden: el.getAttribute('aria-hidden') === 'true' ||
                   !!el.closest('[aria-hidden="true"]'),
      in_main: !!el.closest('main'),
      headings: (el.tagName.match(/^H[1-6]$/) || [])[0] || '',
      lang: el.getAttribute('lang') || (el.closest('[lang]') ? (el.closest('[lang]').getAttribute('lang') || '') : ''),
      document_lang: document.documentElement.getAttribute('lang') || ''
    });
  });

  return {
    title: document.title || '',
    url: location.href,
    lang: document.documentElement.getAttribute('lang') || '',
    elements: elements,
    interactive_count: document.querySelectorAll(INTERACTIVE).length,
    total_elements: document.querySelectorAll('*').length
  };
}
"""

# Calcula a sequencia real de foco pressionando Tab.
_FOCUS_ORDER_SCRIPT = r"""
(maxSteps) => {
  const seen = [];
  const active = () => {
    const el = document.activeElement;
    if (!el || el === document.body) return null;
    const parts = [];
    let node = el;
    let depth = 0;
    while (node && node.nodeType === 1 && depth < 12) {
      let part = node.tagName.toLowerCase();
      if (node.id && document.querySelectorAll('#' + CSS.escape(node.id)).length === 1) {
        parts.unshift('#' + CSS.escape(node.id));
        break;
      }
      const parent = node.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter((c) => c.tagName === node.tagName);
        if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      node = node.parentElement;
      depth += 1;
    }
    const rect = el.getBoundingClientRect();
    return {
      selector: parts.join(' > '),
      tag: el.tagName.toLowerCase(),
      name: (el.getAttribute('aria-label') || el.innerText || el.value || '').trim().slice(0, 120),
      box: [rect.x + window.scrollX, rect.y + window.scrollY, rect.width, rect.height]
    };
  };
  return { seen: seen, active: active, maxSteps: maxSteps };
}
"""


def collect_script() -> str:
    """Script JS de extracao dos elementos relevantes."""
    return _COLLECT_SCRIPT


def focus_script() -> str:
    """Script JS auxiliar para a ordem de foco."""
    return _FOCUS_ORDER_SCRIPT


def clean_box(box: Any) -> list[float] | None:
    """Normaliza a caixa delimitadora vinda do navegador."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x, y, width, height = (float(value) for value in box)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return [round(x, 2), round(y, 2), round(width, 2), round(height, 2)]


def interesting_attributes(attributes: dict[str, Any]) -> dict[str, str]:
    """Filtra atributos relevantes (descarta valores vazios)."""
    return {
        key: str(value)
        for key, value in attributes.items()
        if value not in (None, "") and len(str(value)) < 300
    }
