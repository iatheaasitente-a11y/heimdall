# Hoja de ruta · Profesionalización de Bots Personales (diciembre 2026)

> Plan técnico verificado sobre `main` (22 dic 2026) para `iatheaasitente-a11y/heimdall` (motor común de Heimdall y de los bots personales aislados como Hermes).
> Índice maestro y estado vivo del ecosistema: `aithea/docs/wiki/INDICE.md` y `aithea/docs/wiki/ESTADO.md`.
> **Regla de fusión:** todas las PRs de `heimdall` entran en borrador y **solo Thea** las revisa y fusiona.

---

## 1. Punto de partida verificado en código

- **Base SQLite (`app/database/schema.sql`):** ya cuenta con las tablas clave para la evolución profesional sin migraciones destructivas:
  - `usuarios.preferencias_json` (con restricción `CHECK (json_valid(preferencias_json))`).
  - `dias` (`sueno_horas`, `animo` 1–5, `energia` 1–5, `resumen`, `reflexion`).
  - `bloques_dia` (rejilla de 24 h `hora` 0–23 con `actividad`, `categoria`, `animo`, `energia`, `origen`).
  - `memorias` + `memorias_fts` (FTS5 en 3 capas: `episodica`, `semantica`, `reflexion`).
  - Tablas operativas de `eventos`, `habitos`, `registros_habito`, `objetivos` y `recordatorios`.
- **Conector de Telegram (`app/telegram/conector.py` y `app/services/atajos.py`):**
  - Usa `urllib.request` contra la API de Telegram (`getUpdates`, `sendMessage`, `sendVoice`) con bucle periódico `enviar_recordatorios_vencidos()`.
  - Hoy existen solo 5 atajos de texto (`/dia`, `/habitos`, `/memoria`, `/olvida`, `/exportar`); **no existen** `/menu`, `InlineKeyboardMarkup` ni manejo de `callback_query`.
- **Respaldo LLM (`app/llm/respaldo.py`):** si falla el motor principal (`win3`), salta al respaldo (`win1`) pero solo deja un `_LOG.warning` local, sin métricas visibles para la oficina.

---

## 2. Menú interactivo `/menu` con `InlineKeyboardMarkup`

Objetivo: ofrecer navegación instantánea, profesional y sin latencia de LLM conectada directamente a los servicios SQLite.

| Vista (`callback_data`) | Tablas SQLite consultadas | Acciones inline |
|---|---|---|
| **Hoy** (`menu:hoy`) | `eventos`, `bloques_dia`, `dias` | Ver citas y rejilla 24 h, marcar bloque hecho, pasar a semana. |
| **Mi semana** (`menu:semana`) | `eventos` (7 días), `recordatorios` | Vista lunes–domingo, filtrar huecos libres, ver recordatorios pendientes. |
| **Hábitos** (`menu:habitos`) | `habitos`, `registros_habito` | Listar hábitos activos con racha actual y botón de marcar completado hoy (+1) con un toque. |
| **Objetivos** (`menu:objetivos`) | `objetivos` | Mostrar metas activas con porcentaje de avance y fecha límite; botones rápidos (+10 %, completado). |
| **Ajustes** (`menu:ajustes`) | `usuarios.preferencias_json` | Cambiar nombre con el que se presenta el bot, tono, voz TTS, modo audio/texto y horarios de check-in. |

### Cambios técnicos previstos
- Añadir soporte de `callback_query` + `answerCallbackQuery` + `editMessageText` en `app/telegram/conector.py`.
- Mantener la arquitectura sin dependencias pesadas (biblioteca estándar + servicios de `app/services/`).

---

## 3. Personalización por usuario en `usuarios.preferencias_json`

Sin añadir tablas innecesarias, se estandariza un esquema tipado dentro de `usuarios.preferencias_json` (validado y con valores por defecto seguros):

```json
{
  "bot_name": "Hermes",
  "user_name": "Usuario",
  "tone": "cercano y claro",
  "voice_enabled": false,
  "voice_id": "es_ES-davefx-medium",
  "voice_speed": 1.0,
  "checkins_enabled": true,
  "checkin_morning": "09:00",
  "checkin_night": "21:30",
  "last_morning_date": "",
  "last_night_date": ""
}
```

- **Inyección dinámica:** el constructor del prompt de sistema lee `bot_name`, `user_name` y `tone` en cada turno.
- **Cambio por chat o por menú:** nueva herramienta en `app/tools/persona.py` (`actualizar_preferencias`) para que el usuario pueda pedir *"llámate Luna y pregúntame a las 21:30"* o ajustarlo desde `/menu -> Ajustes`.
- **Voz TTS por usuario:** `app/telegram/voz.py` enviará `?voz=<voice_id>` al servicio compartido `http://voz:8770/tts` (Piper TTS en `aithea`), respetando `voice_enabled` sin duplicar contenedores.

---

## 4. Check-ins proactivos (mañana y noche)

- Se integran en el bucle principal de `app/telegram/conector.py` junto a `enviar_recordatorios_vencidos()`, comprobando la hora local de cada usuario (`usuarios.zona_horaria`).
- **Mañana (`checkin_morning`):** pregunta breve sobre cómo se siente y qué prioridad tiene hoy (solo una vez por fecha usando `last_morning_date`).
- **Noche (`checkin_night`):** pregunta breve sobre qué tal ha ido el día, nivel de energía/ánimo y reflexión.
- **Persistencia:** las respuestas se guardan en `dias` (`animo`, `energia`, `resumen`, `reflexion`) y, cuando el usuario aporta hechos duraderos, en `memorias` (capa `reflexion` o `episodica`).

---

## 5. Emisor de `metricas-bot.json` sin PII (Observabilidad privada)

Para que la oficina detecte fallos conversacionales **antes que el usuario** sin romper jamás el aislamiento:

- Nuevo módulo ligero (p. ej. `app/services/metricas_tecnicas.py`) con contadores en memoria por ventana móvil de 1 hora, volcado de forma atómica cada 60 s a `/app/estado/metricas-bot.json` (ruta configurable por variable de entorno).
- **Campos permitidos únicamente:**
  - `servicio`, `ts`, `ventana_seg`, `turnos_total`
  - `mensaje_degradado`, `sin_sintesis`, `timeouts_ollama`, `fallbacks_win3_a_win1`
  - `errores_herramienta` (diccionario `nombre_herramienta -> entero`, sin argumentos)
  - `latencia_ms_p95`, `voz_errores`, `estado_chat` (`ok | degradado | critico`)
- **Prohibición estricta:** nunca escribir texto de mensajes, respuestas, nombres reales, IDs de Telegram, audio, recuerdos ni rutas privadas.

---

## 6. Fases de entrega en `heimdall`

1. **Fase 1 (prioridad inmediata):** estabilizar conversación (`"think": false`, 12 herramientas de lectura en `HERRAMIENTAS_LECTURA`, `tools` nativas de Ollama, historial 16–20 mensajes, separación clara de identidad).
2. **Fase 2:** implementar emisor de `metricas-bot.json` (0 PII) + tests unitarios que garanticen ausencia de texto privado.
3. **Fase 3A:** implementar `/menu` con `InlineKeyboardMarkup` y `callback_query` (Hoy, Mi semana, Hábitos, Objetivos, Ajustes).
4. **Fase 3B:** añadir preferencias estructuradas (`bot_name`, `tone`, `voice_id`, `voice_enabled`), selector de voz Piper y check-ins proactivos mañana/noche conectados a `dias` y `memorias`.
