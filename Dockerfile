# Heimdall en un contenedor. Los datos (SQLite) van en un volumen montado en /app/data;
# los secretos (token de Telegram, UUID) entran por variables de entorno, nunca en la imagen.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HEIMDALL_DATABASE=/app/data/heimdall.sqlite3

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Usuario sin privilegios; /app/data pertenece a él para que pueda escribir la base de datos.
RUN useradd --create-home --uid 1000 heimdall \
    && mkdir -p /app/data \
    && chown heimdall:heimdall /app/data
USER heimdall

VOLUME ["/app/data"]

# Por defecto, el bot de Telegram. Para una tarea suelta:
#   docker compose run --rm heimdall python -m app.agente --solo-resumen "¿qué tengo mañana?"
CMD ["python", "-m", "app.bot_telegram"]
