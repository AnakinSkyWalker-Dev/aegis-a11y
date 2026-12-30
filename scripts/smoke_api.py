"""Smoke test das interfaces: API HTTP, relatorios HTML/SARIF e persistencia.

Roda sem credencial (backend deterministico) e sem rede externa: a pagina
HTML e servida por um servidor local efemero.

Uso::

    python scripts/smoke_api.py
"""

from __future__ import annotations

import json
import os
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Smoke test **hermetico**: backend deterministico, sem LLM e sem rede
# externa. Sem isso a API usaria o provider configurado (o Ollama local, por
# padrao) e o teste levaria minutos por pagina em CPU.
os.environ["AEGIS_OFFLINE"] = "true"

PAGE = """<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="utf-8"><title>Smoke</title></head>
<body>
  <main>
    <h1>Smoke</h1>
    <img src="grafico.png">
    <a href="/planos">clique aqui</a>
  </main>
</body>
</html>
"""


def main() -> int:
    """Sobe a API em processo e exercita os endpoints principais."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Nao poluir o .aegis/reports real do usuario: smoke fica isolado.
        os.environ["AEGIS_DATA_DIR"] = str(root / "aegis-data")
        (root / "index.html").write_text(PAGE, encoding="utf-8")

        handler = partial(SimpleHTTPRequestHandler, directory=str(root))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}/index.html"
        print(f"página de teste em {url}")

        from fastapi.testclient import TestClient

        from aegis.api.app import app

        failures: list[str] = []

        with TestClient(app) as client:
            health = client.get("/health")
            print("GET /health ->", health.status_code, health.json().get("status"))
            if health.status_code != 200:
                failures.append("/health não respondeu 200")

            info = client.get("/info")
            print("GET /info ->", info.status_code, info.json().get("model", {}).get("provider"))
            if info.status_code != 200:
                failures.append("/info não respondeu 200")

            audit = client.post("/audit", json={"url": url, "include_axe": True, "save": True})
            print("POST /audit ->", audit.status_code)
            if audit.status_code != 200:
                failures.append(f"/audit falhou: {audit.text[:300]}")
            else:
                body = audit.json()
                report_id = body["id"]
                print(
                    "  achados:",
                    len(body["findings"]),
                    "| abstenções:",
                    len(body["abstentions"]),
                    "| cobertura:",
                    len(body["coverage"]["criteria_evaluated"]),
                    "| critérios com cobertura zero:",
                    len(body["coverage"]["criteria_zero_coverage"]),
                )

                html_report = client.get(f"/audits/{report_id}.html")
                print(
                    "GET /audits/{id}.html ->",
                    html_report.status_code,
                    len(html_report.text),
                    "bytes",
                )
                if html_report.status_code != 200 or "<html" not in html_report.text.lower():
                    failures.append("relatório HTML inválido")

                sarif = client.get(f"/audits/{report_id}.sarif")
                print("GET /audits/{id}.sarif ->", sarif.status_code)
                if sarif.status_code != 200:
                    failures.append("relatório SARIF indisponível")
                else:
                    parsed = json.loads(sarif.text)
                    if parsed.get("version") != "2.1.0":
                        failures.append(f"versão SARIF inesperada: {parsed.get('version')}")
                    else:
                        print("  SARIF 2.1.0 ok, runs:", len(parsed.get("runs", [])))

                listing = client.get("/audits")
                print("GET /audits ->", listing.status_code, "itens:", listing.json().get("total"))
                if listing.status_code != 200:
                    failures.append("/audits não respondeu 200")

                search = client.get("/corpus/search", params={"q": "proposito do link", "top_k": 3})
                print("GET /corpus/search ->", search.status_code)
                if search.status_code != 200:
                    failures.append("/corpus/search não respondeu 200")

                metrics = client.get("/metrics")
                print("GET /metrics ->", metrics.status_code, len(metrics.text), "bytes")
                if metrics.status_code != 200:
                    failures.append("/metrics não respondeu 200")

        server.shutdown()

    if failures:
        for failure in failures:
            print(f"[FALHA] {failure}")
        return 1
    print("[OK   ] todas as interfaces responderam")
    return 0


if __name__ == "__main__":
    sys.exit(main())
