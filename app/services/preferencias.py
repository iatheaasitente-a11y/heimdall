"""Ajustes que el menú guarda en ``usuarios.preferencias_json``."""

import os

VOCES = (
    "es_ES-davefx-medium",
    "es_ES-mls_10246-low",
    "es_ES-sharvard-medium",
)
TONOS = ("cercano", "formal", "breve")

__all__ = ["TONOS", "VOCES", "nombre_bot", "nombre_por_defecto", "nombre_valido"]


def nombre_por_defecto() -> str:
    """«Heimdall» o «Hermes», según ``HEIMDALL_ASISTENTE`` (P106): Hermes nunca se presenta como Heimdall.

    Misma regla que ``app.llm.conversacion.asistente_actual`` (los servicios no importan ``app.llm``).
    """
    valor = os.getenv("HEIMDALL_ASISTENTE", "").strip().lower()
    return "Hermes" if valor == "hermes" else "Heimdall"


def nombre_bot(preferencias: dict) -> str:
    """Nombre que elige la persona para el bot. Si no vale, el del asistente (Heimdall o Hermes)."""
    nombre = preferencias.get("nombre_bot")
    if not isinstance(nombre, str):
        return nombre_por_defecto()
    limpio = " ".join(nombre.split())
    if not limpio or len(limpio) > 32 or "\n" in nombre:
        return nombre_por_defecto()
    return limpio


def nombre_valido(texto: str) -> str | None:
    """Devuelve el nombre limpio, o ``None`` si no cabe en una línea de 1 a 32."""
    if not isinstance(texto, str) or "\n" in texto or "\r" in texto:
        return None
    limpio = " ".join(texto.split())
    if not limpio or len(limpio) > 32:
        return None
    return limpio
