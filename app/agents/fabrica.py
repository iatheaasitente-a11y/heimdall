"""Creación de agentes según el tipo y el motor configurados."""

from collections.abc import Callable
from datetime import date, datetime
from uuid import UUID

from app.agents.base import AgenteBase
from app.agents.conversacional import BucleConversacional
from app.agents.personal import AgentePersonal
from app.llm.configuracion import crear_motor
from app.llm.interfaz import MotorLLM
from app.tools.registro import RegistroHerramientas


def crear_agente(
    tipo: str,
    herramientas: RegistroHerramientas,
    hoy_por_usuario: Callable[[UUID], date],
    motor: MotorLLM | None = None,
    modo_llm: str | None = None,
    ahora_por_usuario: Callable[[UUID], datetime] | None = None,
    atajos: Callable | None = None,
    contexto: Callable[[UUID], str] | None = None,
) -> AgenteBase:
    """Crea un agente soportado y configura el motor LLM.

    Raises:
        ValueError: Si ``tipo`` no identifica un agente disponible.
    """
    if tipo != "personal":
        raise ValueError(f"No existe el agente «{tipo}».")
    motor_seleccionado = motor if motor is not None else crear_motor(modo_llm)
    bucle = None
    if motor_seleccionado is not None and callable(
        getattr(motor_seleccionado, "conversar", None)
    ):
        bucle = BucleConversacional(motor_seleccionado, herramientas)
    return AgentePersonal(
        herramientas,
        motor_seleccionado,
        hoy_por_usuario,
        ahora_por_usuario,
        atajos=atajos,
        bucle=bucle,
        contexto=contexto,
    )
