"""Utilidades gerais: texto, HTML, seletores, hashing."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import urlparse, urlunparse

_WHITESPACE_RE = re.compile(r"\s+")
_TAG_RE = re.compile(r"<[^>]+>")


def slugify(value: str, *, max_length: int = 80) -> str:
    """Normaliza um texto para uso em IDs e nomes de arquivo."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")
    return slug[:max_length] or "item"


def collapse_whitespace(text: str) -> str:
    """Colapsa sequencias de whitespace em um unico espaco."""
    return _WHITESPACE_RE.sub(" ", text).strip()


def strip_tags(html: str) -> str:
    """Remove tags HTML mantendo o texto."""
    return collapse_whitespace(_TAG_RE.sub(" ", html))


def truncate(text: str, limit: int, *, suffix: str = "...") -> str:
    """Trunca texto preservando o limite de caracteres."""
    if len(text) <= limit:
        return text
    keep = max(0, limit - len(suffix))
    return text[:keep] + suffix


def sha256_hex(*parts: str | bytes) -> str:
    """Hash estavel (hex) de uma tupla de partes."""
    digest = hashlib.sha256()
    for part in parts:
        chunk = part.encode("utf-8") if isinstance(part, str) else part
        digest.update(chunk)
        digest.update(b"\x00")
    return digest.hexdigest()


def stable_id(prefix: str, *parts: str | bytes) -> str:
    """Identificador curto e reproduzivel."""
    return f"{prefix}_{sha256_hex(*parts)[:12]}"


def normalize_url(url: str) -> str:
    """Normaliza uma URL para auditoria.

    Aceita dominio sem esquema (``store.renext.com.br`` vira
    ``https://store.renext.com.br/``), remove o fragmento e a barra final
    redundante do caminho, preservando query string.
    """
    raw = url.strip()
    if not raw:
        raise ValueError(f"URL inválida: {url!r}")
    if "://" not in raw:
        raw = f"https://{raw.lstrip('/')}"
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"URL inválida: {url!r}")
    parsed = parsed._replace(scheme=parsed.scheme.lower())
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse(parsed._replace(fragment="", path=path))


def same_origin(url_a: str, url_b: str) -> bool:
    """Duas URLs pertencem a mesma origem?"""
    a, b = urlparse(url_a), urlparse(url_b)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def estimate_tokens(text: str) -> int:
    """Estimativa aproximada de tokens (regra de 4 caracteres/token)."""
    return max(1, len(text) // 4)


def parse_css_selector(selector: str) -> list[str]:
    """Divide um seletor em passos legiveis para exibicao."""
    return [part for part in re.split(r"\s*>\s*", selector) if part]


def sentence_case(text: str) -> str:
    """Normaliza capitalize a primeira letra sem alterar o resto."""
    text = text.strip()
    if not text:
        return text
    return text[0].upper() + text[1:]
