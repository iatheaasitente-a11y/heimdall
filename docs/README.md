# heimdall — documentación

Chatbot-agente en Python con dos áreas: asistente personal (horarios, hábitos,
objetivos, recordatorios) y módulo NBA. Principio central: el modelo de
lenguaje interpreta y explica; Python calcula; SQLite conserva los datos.

## Índice
| Documento | Contenido |
|---|---|
| [arquitectura.md](arquitectura.md) | Capas, flujo de una petición, reglas |
| [decisiones.md](decisiones.md) | Decisiones de diseño y motivos |
| [hoja-de-ruta.md](hoja-de-ruta.md) | Qué falta y qué revisar |
| [mejoras-agenda.md](mejoras-agenda.md) | Mejoras de la agenda y sus tests |
| [sesiones/](sesiones/README.md) | Registro de cada sesión de trabajo |
| [historico/dominio.md](historico/dominio.md) | Clases, campos y métodos |
| [historico/base-de-datos.md](historico/base-de-datos.md) | Tablas SQLite y formatos |
| [historico/servicios.md](historico/servicios.md) | Casos de uso y errores |
| [historico/pruebas.md](historico/pruebas.md) | Tests y convenciones |
| [auditoria/claude-2026-12-06.md](auditoria/claude-2026-12-06.md) | Auditoría de código del 6 dic 2026 |
| [auditoria/plan-2026-12-06.md](auditoria/plan-2026-12-06.md) | Plan y estado de las tareas de la auditoría |
| [historico/](historico/) | Planes, auditorías y registros antiguos |

## Estado (3 dic 2026)
- Dominio, esquemas, base SQLite, repositorios, los seis servicios,
  herramientas, agentes y chatbot de terminal: hechos.
- Modo agente para la oficina (`python -m app.agente`): hecho. Ver
  [Usar Heimdall como agente](#usar-heimdall-como-agente).
- Ollama puede estar en esta máquina o en otra de la red de casa / Tailscale
  (`HEIMDALL_OLLAMA_URL`). Si no responde, Heimdall sigue con sus reglas.
- Telegram: el conector está hecho; el script que lo arranca
  (`arrancar_telegram.py`) es local y no está en el repo.
- NBA: solo hay una fuente falsa (`app/domain/nba/falsa.py`).
- Última suite completa: 893 tests aprobados (Python 3.11, 3.12 y 3.13).

## Ejecutar
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q
```
Requiere Python 3.11 o superior (`StrEnum`, `datetime.UTC`). Probado con 3.11, 3.12 y 3.13; el CI usa 3.12 y 3.13.

## Configuración

Todo es opcional y va en variables de entorno (ver `.env.example`). Nunca se
guardan claves ni datos personales en el repo; la base de datos vive en
`data/` y está en `.gitignore`.

| Variable | Para qué | Por defecto |
|---|---|---|
| `HEIMDALL_LLM` | `apagado`, `ollama` o `nube` | `apagado` (solo reglas) |
| `HEIMDALL_OLLAMA_URL` | Dirección de Ollama. Solo `localhost` o IPs privadas / Tailscale | `http://127.0.0.1:11434` |
| `HEIMDALL_MODELO_TEXTO` | Modelo de texto de Ollama | `qwen3:4b` |
| `HEIMDALL_LLM_TIMEOUT` | Segundos máximos por consulta a Ollama | `10` |
| `HEIMDALL_USUARIO_ID` | Usuario del modo agente | — |
| `HEIMDALL_DATABASE` | Base SQLite del modo agente | `data/heimdall.sqlite3` |

## Usar Heimdall como agente

Una tarea en texto entra y sale una línea JSON:

```bash
python -m app.agente --usuario-id <UUID> "recuérdame llamar a mamá mañana a las 9"
```

```json
{"tarea": "...", "motor": "reglas", "ok": true, "necesita_confirmacion": true,
 "confirmada": false, "resultado": {"ok": true, "datos": "Voy a programar ..."}}
```

- `ok`: Heimdall entendió la tarea y no hubo error.
- `necesita_confirmacion`: la tarea cambia datos y no se ha hecho todavía. Hay
  que preguntar a la persona usuaria. Si dice que sí, se repite la misma tarea
  con `--confirmar`. Un agente nunca confirma por su cuenta.
- `motor`: `reglas` u `ollama:<modelo>`.

Desde Python: `from app.agente import ejecutar_tarea`.

Para crear el usuario la primera vez: `python -m app.chatbot --nombre "Tu nombre"`
imprime su UUID.

