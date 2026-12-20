# heimdall

Chatbot-agente en Python para citas, hábitos, objetivos y recordatorios (asistente personal) y, como extra, un módulo NBA. El modelo de lenguaje interpreta y explica; Python calcula; SQLite conserva los datos.

Estado: dominio, servicios, herramientas, agentes, chatbot de terminal y modo agente para la oficina (`python -m app.agente "tarea"` → JSON). 914 tests. Ollama opcional, en local o por Tailscale (`HEIMDALL_OLLAMA_URL`).

Documentación completa en [docs/README.md](docs/README.md). Plan: [docs/ROADMAP.md](docs/ROADMAP.md) · Arquitectura: [docs/arquitectura.md](docs/arquitectura.md) · Reglas para agentes: [CLAUDE.md](CLAUDE.md) · Cambios: [CHANGELOG.md](CHANGELOG.md).

**Proyecto en paralelo** de la oficina aithea (no forma parte de la Oficina SaaS). Los datos personales no salen de win1. Solo Thea fusiona.

Calidad: `python -m pytest -q` · `ruff check` · `gitleaks git .` (o `pre-commit install`).

Ejecutar: `python -m venv .venv`, `.venv\Scripts\Activate.ps1` (Windows) o `source .venv/bin/activate` (Linux/Mac), `pip install -r requirements.txt`, `pytest -q`.
