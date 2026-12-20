"""Memoria por capas. Guardar y olvidar piden confirmación."""

import re
from uuid import UUID

from app.repositories.interfaces import RepositorioMemorias
from app.services.errores import ErrorDeServicio
from app.services.usuarios import ServicioUsuarios

_CAPAS = {"episodica", "semantica", "reflexion"}
_TOKEN = re.compile(r"[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", re.UNICODE)


class MemoriaNoEncontrada(ErrorDeServicio):
    """No hay una memoria con ese id para este usuario."""


class ConsultaMemoriaInvalida(ErrorDeServicio):
    """La búsqueda no tiene palabras utilizables."""


class ServicioMemorias:
    """Alta, búsqueda FTS5 y olvido de memorias de una persona."""

    def __init__(
        self,
        usuarios: ServicioUsuarios,
        repositorio: RepositorioMemorias,
        reloj,
    ) -> None:
        """Inyecta usuarios, repositorio y reloj con zona."""
        self._usuarios = usuarios
        self._repositorio = repositorio
        self._reloj = reloj

    def guardar(
        self,
        usuario_id: UUID,
        capa: str,
        texto: str,
        confirmar: bool = False,
    ) -> dict[str, object]:
        """Guarda un hecho solo con confirmación.

        Sin ella devuelve la pregunta y no escribe.
        """
        self._usuarios.obtener(usuario_id)
        limpio = " ".join(texto.split())
        if capa not in _CAPAS or not limpio:
            raise ConsultaMemoriaInvalida("La memoria necesita capa y texto.")
        if not confirmar:
            return {
                "confirmacion": f"¿Guardo en {capa}: {limpio}? Responde sí o no."
            }
        memoria_id = self._repositorio.guardar(
            usuario_id,
            capa,
            limpio,
            self._reloj(),
        )
        return {"id": memoria_id, "capa": capa, "texto": limpio}

    def buscar(self, usuario_id: UUID, consulta: str, limite: int = 8) -> list[dict[str, object]]:
        """Busca solo en las memorias de ese usuario."""
        self._usuarios.obtener(usuario_id)
        expresion = _expresion_fts(consulta)
        if not expresion:
            raise ConsultaMemoriaInvalida("La búsqueda no tiene palabras.")
        tope = max(1, min(int(limite), 20))
        filas = self._repositorio.buscar(usuario_id, expresion, tope)
        return [
            {
                "id": int(fila["id"]),
                "capa": fila["capa"],
                "texto": fila["texto"],
                "creado": fila["creado"],
            }
            for fila in filas
        ]

    def olvidar(
        self,
        usuario_id: UUID,
        memoria_id: int,
        confirmar: bool = False,
    ) -> dict[str, object]:
        """Borra una memoria propia solo con confirmación."""
        self._usuarios.obtener(usuario_id)
        fila = self._repositorio.obtener(usuario_id, memoria_id)
        if fila is None:
            raise MemoriaNoEncontrada("No hay una memoria tuya con ese número.")
        if not confirmar:
            return {
                "confirmacion": (
                    f"¿Borro la memoria {memoria_id} ({fila['capa']})? "
                    "Responde sí o no."
                )
            }
        if not self._repositorio.olvidar(usuario_id, memoria_id):
            raise MemoriaNoEncontrada("No hay una memoria tuya con ese número.")
        return {"id": memoria_id, "olvidada": True}


def _expresion_fts(consulta: str) -> str:
    """Deja solo palabras y las une con AND para FTS5."""
    palabras = _TOKEN.findall(consulta or "")
    if not palabras:
        return ""
    return " AND ".join(f'"{palabra}"' for palabra in palabras[:8])
