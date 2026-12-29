# syntax=docker/dockerfile:1
# Imagem do Aegis A11Y.
#
# A imagem nao embute modelo de linguagem: o provider padrao e o Ollama local
# (ver docker-compose.yml, servico `ollama`). Isso mantem a imagem pequena e
# deixa claro que o LLM roda na maquina do usuario, com custo zero por token.

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# ---------------------------------------------------------------- dependencias
FROM base AS builder

COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv pip install --system --no-cache .

# ------------------------------------------------------------------ runtime
FROM base AS runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        ca-certificates \
        fonts-liberation \
        libnss3 \
        libnspr4 \
        libatk1.0-0 \
        libatk-bridge2.0-0 \
        libcups2 \
        libdrm2 \
        libxkbcommon0 \
        libxcomposite1 \
        libxdamage1 \
        libxfixes3 \
        libxrandr2 \
        libgbm1 \
        libpango-1.0-0 \
        libcairo2 \
        libasound2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Chromium para a coleta de evidencia (Playwright).
RUN playwright install chromium

COPY corpus /app/corpus

RUN useradd --create-home --uid 1000 aegis \
    && mkdir -p /app/.aegis \
    && chown -R aegis:aegis /app
USER aegis

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

ENTRYPOINT ["aegis"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
