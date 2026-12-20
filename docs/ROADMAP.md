# ROADMAP · Heimdall (y Hermes)

Planificación propia del proyecto. La historia de las fases 1–13 está en [`hoja-de-ruta.md`](hoja-de-ruta.md) y [`revision-fases.md`](revision-fases.md).

## Hecho
- Secretario completo: agenda, recordatorios, hábitos, objetivos, Telegram y Ollama local (fases 1–13).
- Docker en win1 y modo agente para la oficina, que solo devuelve recuentos.
- Hermes (Bruno) con el mismo código, en una caja aislada (`aithea-madre`).
- P95, voz local: en borrador (#38).

## Fase 1 · Profesionalización: el día en 24 h y la memoria (P98, en borrador)
- **Migración SQLite 100 % retrocompatible** (solo tablas e índices nuevos):
  - `dias`: fecha, horas de sueño, ánimo, energía, resumen y reflexión;
  - `bloques_dia`: celdas de 24 h (`hora_ini` 0..23 y `hora_fin` 1..24, actividad, categoría, ánimo, energía, nota y origen voz, texto o inferido);
  - `memorias`: capas episódica, semántica y de reflexiones, con FTS5, separadas de `mensajes`.
- **Extracción estructurada** desde el texto y las notas de voz:
  - rellena las celdas del día, los hábitos y la memoria;
  - siempre con una **confirmación breve de 1 línea** antes de guardar.
- **Telegram:**
  - `/dia` (el día en 24 h, con los huecos);
  - `/habitos`;
  - `/memoria <búsqueda>`;
  - `/olvida <id>`: borra solo esa memoria, con confirmación.
- **Aviso nocturno suave** para rellenar los huecos del día. Respeta la hora de no molestar y sale como mucho una vez al día.

## Fase 2 · Búsqueda web controlada e informe semanal
- **Búsqueda web controlada:**
  - solo con permiso de cada vez, o en una lista de dominios permitidos;
  - **bloquea la LAN, Tailscale (100.64.0.0/10, `*.ts.net`), localhost y las redes privadas**, también tras redirecciones y resolución DNS;
  - sin cookies ni credenciales, con un tope de tamaño y de tiempo;
  - lo que se lee de la web son datos, nunca órdenes.
- **Informe semanal de patrones**, en texto y en voz:
  - sueño, ánimo y energía por bloques; hábitos cumplidos; huecos frecuentes y lo que más se repite;
  - se calcula en Python sobre `dias` y `bloques_dia`, y el LLM solo redacta;
  - el domingo por la noche, respetando la hora de no molestar.
- **Copias:** exportación cifrada de `dias`, `bloques_dia` y `memorias` en la copia nocturna de win1.

## Ideas
- Revisión mensual de objetivos con la memoria semántica.
- Para Hermes: plantilla por usuario (Bruno: escritura diaria) sin tocar el código común.
