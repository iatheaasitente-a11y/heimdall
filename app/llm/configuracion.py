"""Selección explícita del motor mediante ``HEIMDALL_LLM``."""

import os
import time
from collections.abc import Callable, Mapping
from enum import StrEnum

from app.llm.interfaz import MotorLLM
from app.llm.nube import MotorNube
from app.llm.ollama import MotorOllama
from app.llm.planificador import PlanificadorModelos
from app.llm.respaldo import MotorConRespaldo
from app.llm.roles import Catalogo, RolModelo

MODELO_TEXTO_POR_DEFECTO = "qwen3:4b"
MODELO_RESPALDO_POR_DEFECTO = "qwen3:8b"


class ModoLLM(StrEnum):
    """Valores aceptados por la variable de entorno del motor."""

    APAGADO = "apagado"
    OLLAMA = "ollama"
    NUBE = "nube"


_VARIABLES_POR_ROL = {
    RolModelo.TEXTO: "HEIMDALL_MODELO_TEXTO",
    RolModelo.ENRUTADOR: "HEIMDALL_MODELO_ENRUTADOR",
    RolModelo.VISION: "HEIMDALL_MODELO_VISION",
    RolModelo.OCR: "HEIMDALL_MODELO_OCR",
    RolModelo.VOZ: "HEIMDALL_MODELO_VOZ",
}


def crear_catalogo(entorno: Mapping[str, str] | None = None) -> Catalogo:
    """Crea un catálogo desde variables explícitas, sin modificar el entorno.

    Los roles sin nombre de modelo quedan apagados.
    """
    variables = os.environ if entorno is None else entorno
    modelos = {
        rol: nombre.strip()
        for rol, variable in _VARIABLES_POR_ROL.items()
        if (nombre := variables.get(variable, "")).strip()
    }
    return Catalogo(modelos)


def crear_planificador(
    entorno: Mapping[str, str] | None = None,
    reloj: Callable[[], float] = time.monotonic,
) -> PlanificadorModelos:
    """Crea un planificador con los modelos y límites declarados por entorno."""
    return PlanificadorModelos(crear_catalogo(entorno), reloj=reloj)


def crear_motor(modo: str | None = None) -> MotorLLM | None:
    """Crea el motor configurado; por defecto devuelve ``None``.

    Con ``HEIMDALL_LLM=ollama`` usa ``HEIMDALL_MODELO_TEXTO`` o, si no está,
    ``qwen3:4b``; la dirección sale de ``HEIMDALL_OLLAMA_URL``.

    Raises:
        ValueError: Si el modo o la URL de Ollama no son válidos.
    """
    configurado = modo if modo is not None else os.getenv("HEIMDALL_LLM", "apagado")
    try:
        seleccionado = ModoLLM(configurado)
    except ValueError as error:
        opciones = ", ".join(modo.value for modo in ModoLLM)
        raise ValueError(f"HEIMDALL_LLM debe ser uno de: {opciones}.") from error
    if seleccionado == ModoLLM.APAGADO:
        return None
    if seleccionado == ModoLLM.OLLAMA:
        configuracion = crear_catalogo().obtener(RolModelo.TEXTO)
        nombre = (
            configuracion.nombre
            if configuracion is not None
            else MODELO_TEXTO_POR_DEFECTO
        )
        principal = MotorOllama(modelo=nombre)
        url_respaldo = os.getenv("HEIMDALL_OLLAMA_RESPALDO_URL", "").strip()
        if not url_respaldo:
            return principal
        modelo_respaldo = (
            os.getenv("HEIMDALL_MODELO_RESPALDO", "").strip()
            or MODELO_RESPALDO_POR_DEFECTO
        )
        respaldo = MotorOllama(url=url_respaldo, modelo=modelo_respaldo)
        return MotorConRespaldo(principal, respaldo)
    return MotorNube()
