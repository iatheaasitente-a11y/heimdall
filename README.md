# heimdall

Chatbot-agente en Python para citas, hábitos, objetivos y recordatorios (asistente personal) y, como extra, un módulo NBA. El modelo de lenguaje interpreta y explica; Python calcula; SQLite conserva los datos.

Estado: dominio, servicios, herramientas, agentes, chatbot de terminal y modo agente para la oficina (`python -m app.agente "tarea"` → JSON). 888 tests. Ollama opcional, en local o por Tailscale (`HEIMDALL_OLLAMA_URL`).

Documentación completa en [docs/README.md](docs/README.md).

## Estado (5 de diciembre de 2026)

- **Dónde vive:** en **win1** (el Windows con la GPU de 6 GB y Ollama). **Aún no está instalado** en esa máquina.
- **Cómo se instala en win1:** no hace falta Docker. Se clona el repo, se crea un entorno virtual y se pasan los tests. El script de la oficina lo hace con `-ConHeimdall` (deja el clon en `%USERPROFILE%\aithea\repos\heimdall`).
- **Ollama:** en la misma win1. En `.env` usa `HEIMDALL_OLLAMA_URL=http://localhost:11434` (Heimdall no admite nombres como `win1`; solo localhost o una IP privada/Tailscale). El modelo de texto por defecto es `qwen3:4b`.
- **Docker:** es **opcional**. Heimdall funciona sin él. La propuesta está en el borrador [#32](https://github.com/iatheaasitente-a11y/heimdall/pull/32); se decide cuando Thea lo revise.
- **PRs abiertas** (todas en borrador; el sí es de Thea): [#28](https://github.com/iatheaasitente-a11y/heimdall/pull/28), [#30](https://github.com/iatheaasitente-a11y/heimdall/pull/30) (Telegram, sin tokens en el repo), [#31](https://github.com/iatheaasitente-a11y/heimdall/pull/31) (modo solo resumen) y [#32](https://github.com/iatheaasitente-a11y/heimdall/pull/32) (Docker, encima del #31).
- **Datos personales** (agenda, diarios): nunca se suben a este repo. El `.env` se queda solo en win1.

Plan de descargas, máquinas y cómo arrancar Heimdall en la oficina: repo privado [aithea](https://github.com/iatheaasitente-a11y/aithea), rama `grok/plan-descargas` (`docs/trabajo/plan-descargas.md` y `docs/trabajo/agentes/heimdall.md`).

## Cómo ejecutarlo

```text
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows (en Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
pytest -q
```

Para desarrollo (con las herramientas de test): `pip install -r requirements-dev.txt`.
El chatbot: `python -m app.chatbot --nombre "Tu nombre"`. El modo agente: `python -m app.agente "tarea"`.
