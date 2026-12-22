"""Bucle que pregunta al modelo si charla o si llama a una herramienta."""

from collections.abc import Mapping, Sequence

from app.llm.conversacion import DecisionConversacion
from app.tools.base import Herramienta
from app.tools.registro import RegistroHerramientas

MENSAJE_DEGRADADO = (
    "Ahora no llego al modelo. Sigo aquí: puedes usar /dia, /habitos, "
    "/memoria, /exportar o /olvida, o decirme la hora y qué estabas haciendo."
)
# Herramientas que solo leen: el modelo recibe su resultado y lo resume con sus
# palabras (en vez de mandar la salida cruda al chat).
HERRAMIENTAS_LECTURA = frozenset(
    {
        "web_buscar",
        "memoria_buscar",
        "dia_ver",
        "resumen_semanal",
        "hora_actual",
        # P106: las 12 que faltaban
        "habitos_listar",
        "habitos_progreso_del_dia",
        "habitos_racha",
        "agenda_proximo_evento",
        "agenda_huecos_libres",
        "agenda_consultar_evento",
        "agenda_eventos_del_dia",
        "objetivos_listar",
        "recordatorios_listar",
        "recordatorios_pendientes_del_dia",
        "resumen_del_dia",
        "nba_consultar",
        # solo existe si HEIMDALL_HERRAMIENTAS_OFICINA=1; también es de lectura
        "oficina_estado",
    }
)
PASOS_CONVERSACION = 5
MENSAJES_RECIENTES = 20
SIN_SINTESIS = (
    "He consultado los datos, pero no he podido resumirlos ahora. "
    "Prueba de nuevo o usa /dia, /habitos, /memoria o /exportar."
)


class BucleConversacional:
    """Hasta cinco decisiones por turno. El agente aplica las herramientas."""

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
        if texto and (not mensajes or mensajes[-1].get("content") != texto):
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
    """Conserva el contexto de sistema y los últimos 20 mensajes de charla.

    Omite los mensajes internos de confirmación: no deben ensuciar al modelo.
    """
    sistema = []
    dialogo = []
    for mensaje in historial:
        if mensaje.get("interno"):
            continue
        pieza = {
            "role": str(mensaje.get("role", "user")),
            "content": str(mensaje.get("content", "")),
        }
        if pieza["role"] == "system":
            sistema.append(pieza)
        else:
            dialogo.append(pieza)
    return sistema + dialogo[-MENSAJES_RECIENTES:]
