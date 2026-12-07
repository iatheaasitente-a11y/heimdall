# heimdall

Chatbot-agente en Python para citas, hábitos, objetivos y recordatorios (asistente personal) y, como extra, un módulo NBA. El modelo de lenguaje interpreta y explica; Python calcula; SQLite conserva los datos.

Estado: dominio, servicios, herramientas, agentes, chatbot de terminal y modo agente para la oficina (`python -m app.agente "tarea"` → JSON). 914 tests. Ollama opcional, en local o por Tailscale (`HEIMDALL_OLLAMA_URL`).

Documentación completa en [docs/README.md](docs/README.md).

Ejecutar: `python -m venv .venv`, `.venv\Scripts\Activate.ps1` (Windows) o `source .venv/bin/activate` (Linux/Mac), `pip install -r requirements.txt`, `pytest -q`.
