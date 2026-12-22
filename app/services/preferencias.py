"""Ajustes que el menú guarda en ``usuarios.preferencias_json``."""

VOCES = (
    "es_ES-davefx-medium",
    "es_ES-mls_10246-low",
    "es_ES-sharvard-medium",
)
TONOS = ("cercano", "formal", "breve")

__all__ = ["TONOS", "VOCES", "nombre_bot", "nombre_valido"]


def nombre_bot(preferencias: dict) -> str:
    """Nombre que elige la persona para el bot. Si no vale, «Heimdall»."""
    nombre = preferencias.get("nombre_bot")
    if not isinstance(nombre, str):
        return "Heimdall"
    limpio = " ".join(nombre.split())
    if not limpio or len(limpio) > 32 or "\n" in nombre:
        return "Heimdall"
    return limpio


def nombre_valido(texto: str) -> str | None:
    """Devuelve el nombre limpio, o ``None`` si no cabe en una línea de 1 a 32."""
    if not isinstance(texto, str) or "\n" in texto or "\r" in texto:
        return None
    limpio = " ".join(texto.split())
    if not limpio or len(limpio) > 32:
        return None
    return limpio
