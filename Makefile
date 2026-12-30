# Aegis A11Y - comandos de desenvolvimento.
#
# Uso: make <alvo>. Os alvos nao assumem nada sobre credenciais: o provider
# padrao e o Ollama local (veja .env.example).

PY := python
VENV := .venv
BIN := $(VENV)/Scripts/python # Windows
BIN_UNIX := $(VENV)/bin/python # Linux/macOS
PYTHON := $(shell test -f $(BIN) && echo $(BIN) || echo $(BIN_UNIX))

.DEFAULT_GOAL := help
.PHONY: help install install-all lint format typecheck test cov corpus corpus-check \
        dataset-check eval eval-live eval-judge doctor audit serve mcp dashboard build \
        docker-build docker-up docker-down clean

help: ## Lista os alvos disponiveis
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## Instala o pacote em modo editavel com as ferramentas de dev
	uv pip install -e ".[dev]"

install-all: ## Instala com todos os extras (dashboard, local, postgres)
	uv pip install -e ".[dev,local,dashboard]"

lint: ## Verifica estilo (ruff)
	ruff check src evals tests scripts dashboard

format: ## Formata o codigo (ruff format)
	ruff format src evals tests scripts dashboard

typecheck: ## Verifica tipos (mypy --strict)
	mypy src evals scripts tests dashboard

test: ## Roda a suite de testes
	pytest -q

cov: ## Roda os testes com cobertura
	pytest -q --cov=src/aegis --cov-report=term-missing --cov-report=xml

corpus: ## Rebuild do corpus normativo a partir das fontes da W3C
	$(PYTHON) -m aegis.cli corpus build --rebuild

corpus-check: ## Confere o corpus versionado no repositorio
	$(PYTHON) scripts/check_corpus.py

dataset-check: ## Confere o conjunto golden (paginas de controle realmente limpas)
	$(PYTHON) scripts/check_dataset.py

eval: ## Gate offline (hermetico, sem rede e sem credencial)
	$(PYTHON) -m evals.run_eval --suite golden --offline --fail-on-regression

eval-live: ## Suite golden com o LLM real (usa o provider configurado)
	$(PYTHON) -m evals.run_eval --suite golden --json .aegis/eval-live.json

eval-judge: ## Suite golden com LLM-as-a-judge de outro fornecedor
	$(PYTHON) -m evals.run_eval --suite golden --judge --json .aegis/eval-judge.json

doctor: ## Diagnostico do ambiente
	$(PYTHON) -m aegis.cli doctor

audit: ## Audita uma URL (make audit URL=https://exemplo.com)
	$(PYTHON) -m aegis.cli audit $(URL)

serve: ## Sobe a API HTTP
	$(PYTHON) -m aegis.cli serve --host 0.0.0.0 --port 8000

mcp: ## Sobe o servidor MCP (stdio)
	$(PYTHON) -m aegis.cli mcp

dashboard: ## Sobe o dashboard Streamlit
	streamlit run dashboard/app.py

build: ## Gera o pacote (sdist + wheel)
	uv build

docker-build: ## Constroi a imagem Docker
	docker compose build

docker-up: ## Sobe a stack completa (ollama + api + dashboard)
	docker compose up -d

docker-down: ## Derruba a stack
	docker compose down

clean: ## Remove artefatos de build e cache
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache htmlcov coverage.xml
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
