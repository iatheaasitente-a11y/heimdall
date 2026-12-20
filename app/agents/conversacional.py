"""Bucle que pregunta al modelo si charla o si llama a una herramienta."""

from collections.abc import Mapping, Sequence

from app.llm.conversacion import DecisionConversacion
from app.tools.base import Herramienta
from app.tools.registro import RegistroHerramientas

MENSAJE_DEGRADADO = (
    "Ahora no llego al modelo. Sigo aquí: puedes usar /dia, /habitos, "
    "/memoria o /olvida, o decirme la hora y qué estabas haciendo."
)


class BucleConversacional:
    """Una decisión por turno. El agente aplica la herramienta aparte."""

    def __init__(self, motor, herramientas: RegistroHerramientas) -> None:
        """Guarda el motor que implementa ``conversar`` y el catálogo."""
        self._motor = motor
        self._herramientas = herramientas

    def decidir(
        self,
        historial: Sequence[Mapping[str, str]],
        texto: str,
    ) -> DecisionConversacion:
        """Pide al modelo una decisión sobre el mensaje actual."""
        mensajes = _recientes(historial)
        if not mensajes or mensajes[-1].get("content") != texto:
            mensajes.append({"role": "user", "content": texto})
        definiciones = [_definicion(item) for item in self._herramientas.listar()]
        return self._motor.conversar(mensajes, definiciones)


def _definicion(herramienta: Herramienta) -> dict[str, object]:
    return {
        "name": herramienta.nombre,
        "description": herramienta.descripcion,
        "parameters": herramienta.esquema_json(),
    }


def _recientes(historial: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """Conserva los últimos ocho mensajes de texto."""
    recientes = [dict(mensaje) for mensaje in historial[-8:]]
    return [
        {"role": str(mensaje.get("role", "user")), "content": str(mensaje.get("content", ""))}
        for mensaje in recientes
    ]
