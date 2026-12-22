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
| [hoja-de-ruta-bots-2026-12.md](hoja-de-ruta-bots-2026-12.md) | Hoja de ruta dic 2026: `/menu`, personalización, voz, check-ins y métricas sin PII |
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
- Telegram: `python -m app.bot_telegram` (o `arrancar_heimdall.ps1` en
  Windows). El token y los IDs van en variables de entorno, nunca en el repo.
- NBA: solo hay una fuente falsa (`app/domain/nba/falsa.py`).
- Última suite completa: 914 tests aprobados (Python 3.11, 3.12 y 3.13).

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
| `HEIMDALL_MODELO_TEXTO` | Modelo principal. En la máquina grande, `qwen3:30b` | `qwen3:4b` |
| `HEIMDALL_OLLAMA_RESPALDO_URL` | Ollama de respaldo si el principal no responde | vacío |
| `HEIMDALL_MODELO_RESPALDO` | Modelo de respaldo | `qwen3:8b` |
| `HEIMDALL_HERRAMIENTAS_OFICINA` | `0` aísla el bot; `1` abre el puente local | `0` |
| `HEIMDALL_BUSQUEDA_URL` | Búsqueda web de solo lectura. Vacío = no sale a la red | vacío |
| `HEIMDALL_BUSQUEDA_TIMEOUT` | Segundos máximos de esa lectura | `5` |
| `HEIMDALL_BUSQUEDA_MAX_BYTES` | Bytes máximos leídos | `16384` |
| `HEIMDALL_LLM_TIMEOUT` | Segundos máximos por consulta a Ollama | `10` |
| `HEIMDALL_ASISTENTE` | Quién habla: `heimdall` o `hermes` (cada uno con su identidad; otro valor = `heimdall`) | `heimdall` |
| `HEIMDALL_USUARIO_ID` | Usuario del modo agente y de Telegram | — |
| `HEIMDALL_DATABASE` | Base SQLite (modo agente y Telegram) | `data/heimdall.sqlite3` |
| `TELEGRAM_BOT_TOKEN` | Token del bot de Telegram | — |
| `TELEGRAM_CHAT_ID` | ID numérico de tu chat (o varios, separados por comas) | — |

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

Con `--solo-resumen` la respuesta no lleva `resultado` sino `resumen`: solo
recuentos, fechas y el estado (por ejemplo «2026-12-04: 1 evento,
2 recordatorios, 0 hábitos pendientes.»), sin títulos, nombres, mensajes ni
identificadores. Es el modo que debe usar el `secretario` de la oficina para
que los datos personales no salgan de Madre.

Desde Python: `from app.agente import ejecutar_tarea` (`solo_resumen=True`).

Para crear el usuario la primera vez: `python -m app.chatbot --nombre "Tu nombre"`
imprime su UUID.

## Telegram

En la máquina de Heimdall (Madre), con las variables de arriba definidas:

```bash
python -m app.bot_telegram
```

En Windows, `arrancar_heimdall.ps1` comprueba las variables, precarga
`qwen3:4b` en Ollama y arranca el bot. El primer mensaje te pedirá tu zona
horaria (por ejemplo `Europe/Madrid`). Los recordatorios llegan por Telegram
cuando toca.

## Docker

En Madre (win1), con Docker Desktop instalado y Ollama funcionando en la propia máquina:

```bash
cp .env.example .env        # rellena TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID y HEIMDALL_USUARIO_ID
docker compose build
docker compose run --rm heimdall sh -c 'echo /salir | python -m app.chatbot --database "$HEIMDALL_DATABASE" --nombre "Tu nombre"'
#   ↑ solo la primera vez: imprime el UUID que va en HEIMDALL_USUARIO_ID
docker compose up -d        # arranca el bot de Telegram
docker compose logs -f heimdall
docker compose run --rm heimdall python -m app.agente --solo-resumen "¿qué tengo mañana?"
```

- La base de datos vive en el volumen de Docker `heimdall-datos`, no en una carpeta: así el
  contenedor (que no corre como administrador) puede escribirla. Copia de seguridad:
  `docker compose cp heimdall:/app/data/heimdall.sqlite3 ./copia.sqlite3`.
- Ollama queda fuera del contenedor; Heimdall lo llama en `http://host.docker.internal:11434`
  (el único nombre, junto a `localhost`, que acepta además de IPs privadas).
- Los secretos solo están en `.env` (en `.gitignore`) y nunca entran en la imagen (`.dockerignore`).
- Caja cerrada: usuario `heimdall` sin privilegios, disco de solo lectura (solo se escribe en
  `/app/data` y en `/tmp`), sin capacidades (`cap_drop: ALL`) y sin poder ganar privilegios
  (`no-new-privileges`). Sin modo privilegiado ni el socket de Docker.
- `docker compose ps` enseña si está sano (`healthy`): el healthcheck abre la base de datos en solo lectura.

