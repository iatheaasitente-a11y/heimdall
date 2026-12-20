# Arquitectura

## Capas (de fuera hacia dentro)

    Chatbot (interfaz, herramientas)
      -> Router / fábrica de agentes
        -> Agentes (personal, NBA)
          -> Servicios (lógica de aplicación)
            -> Repositorios -> SQLite
          -> Fuente NBA (interfaz inyectada)
    Telegram (adaptador de texto, identidad inyectada)
      -> Router / conversaciones

    Dominio (app/domain) y Esquemas (app/schemas) los usan todas las capas.

Hoy existen el dominio, los esquemas, la base de datos SQLite, los repositorios
SQLite y los servicios: usuarios, agenda, recordatorios, hábitos, objetivos,
conversaciones, día (24 celdas) y memoria por capas.

SQLite usa WAL en bases en archivo y `schema_version` para aplicar migraciones
secuenciales. La migración 1 protege `mensajes` contra `UPDATE` y `DELETE`;
las cascadas foráneas permanecen sin cambios y su política sigue pendiente.
La migración 2 exige las tablas del día, de las celdas y de la memoria con FTS5.

## Reglas
1. `app/domain` es puro: sin SQL, sin FastAPI, sin librerías de IA, sin I/O.
2. Los datos externos entran por esquemas Pydantic antes de crear objetos de dominio.
3. El modelo de lenguaje nunca accede a la base de datos; solo llama a
   herramientas que usan servicios.
4. Los agentes no contienen lógica de negocio: delegan en servicios.
5. Fechas siempre con zona horaria; se guardan en UTC.
6. La interpretación de expresiones naturales de fecha recibe el instante de
   referencia con zona; no consulta relojes ni zonas globales.

## Ejemplo: "¿qué tengo hoy?"
1. El agente detecta la intención y llama a una herramienta.
2. La herramienta pide al servicio los eventos, hábitos y recordatorios del usuario.
3. `resumen_del_dia` calcula el resultado en Python, sin modelo de lenguaje.
4. El modelo, si se usa, solo redacta la respuesta con ese resultado.

## Fronteras de importación
Las vigila `tests/test_importaciones.py`, que analiza los `import` con `ast`
sin ejecutar código. Cada fallo indica archivo y línea.

| Capa | Puede importar | Bibliotecas externas |
|---|---|---|
| `domain` | `domain` | No |
| `schemas` | `domain`, `schemas` | Sí |
| `database` | `database` | No |
| `repositories` | `domain`, `database`, `repositories` | No |
| `services` | `domain`, `schemas`, `repositories.interfaces`, `services` | No |
| `tools` | `domain`, `schemas`, `services`, `tools` | Sí |
| `llm` | solo `llm` | No |
| `agents` | `domain.message`, `domain.lenguaje_fechas`, `llm`, `tools`, `agents` | Sí |
| `chatbot` | `composicion`, `database`, `domain.message`, `llm.configuracion`, `llm.ollama` | No |
| `agente` | `chatbot`, `composicion`, `database`, `llm.configuracion`, `llm.interfaz`, `llm.ollama`, `services.errores` | No |
| `telegram` | `agents.router`, `domain.message`, `domain.relations`, `services`, `telegram` | No |
| `bot_telegram` | `composicion`, `database`, `llm.configuracion`, `llm.ollama`, `services.errores`, `telegram` | No |

- `sqlite3` solo se usa en `database` y `repositories`.
- Las implementaciones `sqlite_*` solo las importa `app/composicion.py`,
  que es el único archivo exento.
- `app/chatbot.py` es el punto de entrada de terminal y tiene sus dependencias
  explícitas en `REGLAS` de `tests/test_importaciones.py`. Con
  `--usuario-id X --mensaje "..."` (repetible) procesa esos mensajes, imprime
  una línea JSON por respuesta y termina: así lo usa `aithea-oficina` como
  agente secretario. Las confirmaciones pendientes viven en memoria, por eso el
  «sí» va en la misma llamada (`--mensaje "..." --mensaje sí`).
- `app/agente.py` es el modo agente para la oficina (`aithea`):
  `python -m app.agente --usuario-id X "tarea"` imprime un solo JSON con
  `ok`, `tarea`, `motor`, `necesita_confirmacion`, `confirmada` y `resultado`.
  Si la tarea propone un cambio, no lo ejecuta: devuelve
  `necesita_confirmacion: true`. Cuando la persona usuaria dice que sí, la
  oficina repite la tarea con `--confirmar`. Comprueba antes que Ollama
  responde (`/api/version`, 2 s) y, si no, trabaja solo con reglas.
  Con `--solo-resumen` devuelve `resumen` (recuentos y fechas) en lugar de
  `resultado`, para agentes que no deben ver datos personales.
- `app/bot_telegram.py` arranca Telegram (`python -m app.bot_telegram`): lee
  `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` y `HEIMDALL_USUARIO_ID` del entorno,
  asocia esos chats a ese usuario y alterna el envío de recordatorios vencidos
  con una consulta de mensajes (long polling de 25 s).
- `app/telegram/` usa un mapeo inyectado de `chat_id` a `usuario_id`; solo su
  configuración lee `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`. No crea usuarios,
  no usa webhook y comparte el router y las conversaciones con el teclado.
- Para permitir una dependencia nueva hay que ampliar `REGLAS` en el test y dejarlo escrito aquí.

## Herramientas

Cada herramienta declara argumentos en un modelo Pydantic del que obtiene su
esquema JSON. El `usuario_id` se pasa por separado desde el sistema y nunca
forma parte de los argumentos del modelo. Las herramientas delegan en servicios
y convierten sus resultados a JSON; los textos se limitan a 500 caracteres y
los valores numéricos rechazan NaN e infinito. Los `ErrorDeServicio` se devuelven
como errores estructurados. Las operaciones internas de recordatorios no se exponen.
Los fallos inesperados de SQLite, E/S o serialización se registran y devuelven
un error genérico, sin exponer detalles internos.
Los selectores de hábito, objetivo, evento y recordatorio aceptan UUID o nombre
exacto sin distinguir mayúsculas ni tildes; la búsqueda se limita al usuario.
Una selección ausente o ambigua devuelve candidatos, y hay herramientas para
listar hábitos y recordatorios.

La resolución de esos nombres y la comprobación común de existencia y propiedad
pertenecen a `app/services/`. Las herramientas validan la forma del selector y
traducen sus argumentos a una llamada al servicio; no consultan repositorios ni
replican reglas de selección.

El chatbot confirma el mensaje del usuario antes de ejecutar el agente. Si falla
el procesamiento, conserva ese turno y guarda una respuesta de error cuando la
base sigue disponible.
`sqlite3` permanece reservado al acceso a datos; `tools` y `chatbot` solo pueden
importarlo para traducir sus excepciones, no para ejecutar consultas SQL.

La capa `app/llm` devuelve únicamente intención, campos y confianza. El catálogo
inyectado asigna modelos explícitos a TEXTO, ENRUTADOR, VISION, OCR y VOZ; sin
configuración, cada rol queda apagado. Las variables son
`HEIMDALL_MODELO_TEXTO`, `HEIMDALL_MODELO_ENRUTADOR`,
`HEIMDALL_MODELO_VISION`, `HEIMDALL_MODELO_OCR` y `HEIMDALL_MODELO_VOZ`.
Ollama usa `urllib`, timeouts por rol y ningún reintento. Con
`HEIMDALL_LLM=ollama` el modelo de texto por defecto es `qwen3:4b` y la
dirección sale de `HEIMDALL_OLLAMA_URL` (por defecto `127.0.0.1:11434`). Solo
se aceptan `localhost` e IPs de loopback, red privada o Tailscale
(`100.64.0.0/10`); los nombres DNS se rechazan para que los mensajes no salgan
de casa; el motor nube sigue
siendo un esqueleto sin credenciales ni red y no hay fallback silencioso.

El planificador usa un lock compartido dentro del proceso. Antes de cambiar de
modelo solicita su descarga (`keep_alive: 0`) y verifica `/api/ps`; si no
confirma la descarga o que solo el modelo solicitado quedó cargado, falla
cerrado. Los plazos monotónicos por rol y el umbral mínimo de confianza (0,70)
están en [`plan-llm.md`](./plan-llm.md). El lock no coordina otros procesos ni
otros clientes de Ollama, así que no garantiza exclusión frente a ellos.
Los nombres de modelo sin etiqueta se normalizan a `:latest` tanto al guardar
el catálogo como al comparar la salida de `/api/ps`.
Los frenos limitan consultas por conversación y tratan la confianza ausente,
ilegible o fuera de rango como baja. Antes de ejecutar, el agente comprueba que
la herramienta y sus argumentos pertenecen al catálogo; al motor solo pasa los
últimos cuatro turnos y, si hay una aclaración pendiente, la pregunta bajo
`esperando` en un mensaje de rol no privilegiado.

Las operaciones LLM de cancelar, reprogramar o cambiar estado requieren una
confirmación explícita. La propuesta JSON la crea la aplicación, la vincula al
usuario y a la conversación y conserva la herramienta con sus argumentos
validados; al confirmar, la herramienta vuelve a validar permisos y estado.
El chatbot abre `BEGIN IMMEDIATE`, lee el historial reciente y guarda el
resultado dentro de la misma transacción que ejecuta la operación. Así, dos
confirmaciones concurrentes no pueden reutilizar la misma propuesta. El
historial reciente usa el orden de inserción para desempatar marcas de tiempo
iguales. No se modifican ni eliminan mensajes y no se añade una tabla de estado.

Los motores de VISION y OCR aceptan rutas locales a imágenes JPEG o PNG.
`app/llm/vision.py` aplica los límites de tamaño y dimensiones aprobados,
rechaza enlaces simbólicos y comprueba el tamaño antes de leer. El planificador
pasa los bytes ya validados al motor y evita releer el archivo. Visión solo
admite endpoints HTTP(S) locales. La imagen se envía como entrada multimodal.
El contrato de salida sigue siendo intención, campos y confianza; los tests
usan motores falsos y no requieren Ollama.

La entrada de voz valida WAV PCM sin comprimir mediante `wave`, con límites
de tamaño y duración. Incluye un transcriptor falso; `MotorOllamaVoz` permanece
como esqueleto y no realiza llamadas de red. El planificador rechaza el rol
VOZ hasta que haya una implementación operativa.

El conector de Telegram queda cerrado si no hay credencial y chats válidos.
Solo procesa textos de chats privados permitidos con asociación inyectada a un
usuario existente; antes de activarlo solicita y guarda la zona horaria IANA.
El texto se conserva como mensaje de usuario y pasa al mismo router. Cada
actualización se confirma antes de avanzar el offset; los fallos revierten el
cambio, se registran sin detalles y continúan tras una pausa inyectada. Si no
se puede revertir, el ciclo se detiene para no confirmar cambios parciales. Las
respuestas se formatean sin JSON ni UUID internos y se dividen en fragmentos
de hasta 4096 caracteres. Usa long polling `getUpdates` y transporte `urllib`
inyectable; los errores no contienen la URL con token.

`AgentePersonal` evalúa primero patrones deterministas y delega en herramientas.
Las reglas interpretan fechas con `app/domain/lenguaje_fechas.py`; si faltan
datos, la hora es ambigua o hay varios nombres candidatos, piden aclaración.
Solo si no hay una regla aplicable y se configura un motor consulta el LLM; el
agente no contiene lógica de negocio.

`app/domain/lenguaje_fechas.py` interpreta expresiones de fecha y hora con la
zona del `datetime` inyectado. No depende de Pydantic ni de otras librerías.

El módulo NBA solo define el contrato `FuenteNBA` y una implementación falsa
para pruebas. La herramienta se registra únicamente cuando la composición
recibe una fuente; no hay conexiones a servicios externos ni API real.
