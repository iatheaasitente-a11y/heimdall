"""Emisor de ``metricas-bot.json``: solo contadores técnicos, nunca texto de chat."""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

_EVENTOS = ("degraded_reply", "sin_sintesis", "ollama_timeout", "fallback_win1")
_HERRAMIENTA = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_CADA_S = 60


class EmisorMetricas:
    """Cuenta en memoria y vuelca el JSON como mucho una vez por minuto."""

    def __init__(self, ruta: str | None = None) -> None:
        """``ruta`` vacía no escribe. Si no se pasa, mira ``HEIMDALL_METRICAS_RUTA``."""
        if ruta is None:
            ruta = os.environ.get("HEIMDALL_METRICAS_RUTA") or ""
        self.ruta = ruta
        self.degraded_reply = 0
        self.sin_sintesis = 0
        self.ollama_timeout = 0
        self.fallback_win1 = 0
        self.tool_errors: dict[str, int] = {}
        self._muestras: list[int] = []
        self._ultimo: float | None = None

    def anotar(self, evento: str, herramienta: str | None = None) -> None:
        """Suma un contador. Un nombre de herramienta raro no se guarda."""
        if evento in _EVENTOS:
            setattr(self, evento, getattr(self, evento) + 1)
            return
        if evento != "tool_errors" or not herramienta or _HERRAMIENTA.fullmatch(herramienta) is None:
            return
        if herramienta not in self.tool_errors and len(self.tool_errors) >= 20:
            return
        self.tool_errors[herramienta] = self.tool_errors.get(herramienta, 0) + 1

    def anotar_latencia(self, ms: int) -> None:
        """Guarda un tiempo en milisegundos para calcular el percentil 95."""
        if isinstance(ms, bool) or not isinstance(ms, int) or ms < 0:
            return
        self._muestras.append(ms)
        del self._muestras[:-200]

    def escribir_si_toca(self, ahora: float) -> bool:
        """Escribe el JSON si pasó un minuto. Sin ruta, no hace nada."""
        if not self.ruta:
            return False
        if self._ultimo is not None and ahora - self._ultimo < _CADA_S:
            return False
        self._ultimo = ahora
        self._volcar(ahora)
        return True

    def _p95(self) -> int:
        if not self._muestras:
            return 0
        ordenadas = sorted(self._muestras)
        indice = min(len(ordenadas) - 1, max(0, round(0.95 * (len(ordenadas) - 1))))
        return ordenadas[indice]

    def _volcar(self, ahora: float) -> None:
        datos = {
            "degraded_reply": self.degraded_reply,
            "sin_sintesis": self.sin_sintesis,
            "ollama_timeout": self.ollama_timeout,
            "fallback_win1": self.fallback_win1,
            "tool_errors": dict(self.tool_errors),
            "latencia_p95_ms": self._p95(),
            "updated_at": datetime.fromtimestamp(ahora, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        destino = Path(self.ruta)
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporal = destino.with_name(destino.name + ".tmp")
        temporal.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
        os.replace(temporal, destino)
