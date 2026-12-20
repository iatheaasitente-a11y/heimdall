"""Memoria por capas. Guardar y olvidar piden confirmación."""

import re
from unicodedata import combining, normalize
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
        if _ya_guardada(self._repositorio.textos(usuario_id, capa), limpio):
            return {"mensaje": "Eso ya está en la memoria."}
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

    def nucleo(self, usuario_id: UUID, limite: int = 8) -> str:
        """Bloque corto de hechos vigentes. Sin identificadores."""
        self._usuarios.obtener(usuario_id)
        tope = max(1, min(int(limite), 12))
        lineas = []
        for fila in self._repositorio.recientes(usuario_id, tope):
            texto = " ".join(str(fila["texto"]).split())
            if len(texto) > 160:
                texto = texto[:157] + "..."
            lineas.append(f"- ({fila['capa']}) {texto}")
        return "\n".join(lineas)

    def listar(self, usuario_id: UUID, limite: int = 40) -> list[dict[str, object]]:
        """Lista hechos vigentes del propio usuario, sin identificadores."""
        self._usuarios.obtener(usuario_id)
        tope = max(1, min(int(limite), 80))
        return [
            {"capa": fila["capa"], "texto": fila["texto"]}
            for fila in self._repositorio.recientes(usuario_id, tope)
        ]


def _ya_guardada(textos, nuevo: str) -> bool:
    """Compara sin mayúsculas, acentos ni espacios repetidos."""
    clave = _normalizar(nuevo)
    return any(_normalizar(str(texto)) == clave for texto in textos)


def _normalizar(texto: str) -> str:
    plano = normalize("NFKD", texto.casefold())
    plano = "".join(caracter for caracter in plano if not combining(caracter))
    return " ".join(plano.split())


def _expresion_fts(consulta: str) -> str:
    """Deja solo palabras y las une con AND para FTS5."""
    palabras = _TOKEN.findall(consulta or "")
    if not palabras:
        return ""
    return " AND ".join(f'"{palabra}"' for palabra in palabras[:8])
