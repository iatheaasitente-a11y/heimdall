"""Atajos opcionales de Telegram. No sustituyen a la conversación."""

from uuid import UUID

from app.services.dia import ServicioDia, texto_dia
from app.services.errores import ErrorDeServicio
from app.services.habitos import ServicioHabitos
from app.services.informe import texto_exportacion
from app.services.memorias import MemoriaNoEncontrada, ServicioMemorias


class Atajos:
    """Ejecuta ``/dia``, ``/habitos``, ``/memoria``, ``/olvida`` y ``/exportar``."""

    def __init__(
        self,
        dia: ServicioDia,
        habitos: ServicioHabitos,
        memorias: ServicioMemorias,
        hoy,
        ahora=None,
    ) -> None:
        """Inyecta los servicios y la fecha local de cada persona."""
        self._dia = dia
        self._habitos = habitos
        self._memorias = memorias
        self._hoy = hoy
        self._ahora = ahora

    def __call__(
        self,
        usuario_id: UUID,
        conversacion_id: UUID,
        texto: str,
        historial,
    ) -> dict[str, object] | None:
        """Devuelve la respuesta del atajo, o ``None`` si no es un atajo."""
        del historial
        orden = _parsear(texto)
        if orden is None:
            return None
        nombre, resto = orden
        try:
            return self._ejecutar(usuario_id, conversacion_id, nombre, resto)
        except (ErrorDeServicio, MemoriaNoEncontrada) as error:
            return {"ok": False, "error": str(error)}

    def _ejecutar(self, usuario_id, conversacion_id, nombre, resto):
        if nombre == "/dia":
            fecha = resto or self._hoy(usuario_id).isoformat()
            return {"ok": True, "datos": texto_dia(self._dia.ver(usuario_id, fecha))}
        if nombre == "/habitos":
            habitos = self._habitos.listar_habitos(usuario_id, solo_activos=True)
            if not habitos:
                return {"ok": True, "datos": "No hay hábitos activos."}
            lineas = [f"- {habito.nombre}" for habito in habitos]
            return {"ok": True, "datos": "Hábitos:\n" + "\n".join(lineas)}
        if nombre == "/memoria":
            if not resto:
                return {"ok": False, "error": "Escribe /memoria y las palabras a buscar."}
            encontradas = self._memorias.buscar(usuario_id, resto)
            if not encontradas:
                return {"ok": True, "datos": "No hay memorias con esas palabras."}
            lineas = [
                f"#{fila['id']} ({fila['capa']}) {fila['texto']}" for fila in encontradas
            ]
            return {"ok": True, "datos": "\n".join(lineas)}
        if nombre == "/olvida":
            if not resto.isdigit():
                return {"ok": False, "error": "Escribe /olvida y el número de la memoria."}
            memoria_id = int(resto)
            self._memorias.olvidar(usuario_id, memoria_id, confirmar=False)
            return {
                "ok": False,
                "error": "¿Borro esa memoria? Responde sí o no.",
                "confirmacion_pendiente": {
                    "usuario_id": str(usuario_id),
                    "conversacion_id": str(conversacion_id),
                    "herramienta": "memoria_olvidar",
                    "campos": {"memoria_id": memoria_id, "confirmar": True},
                    "requiere_reconfirmacion": False,
                },
            }
        if nombre == "/exportar":
            if self._ahora is None:
                return {"ok": False, "error": "Ahora no puedo exportar."}
            return {
                "ok": True,
                "datos": texto_exportacion(
                    self._dia,
                    self._habitos,
                    self._memorias,
                    usuario_id,
                    self._ahora(usuario_id),
                ),
            }
        return None


def _parsear(texto: str) -> tuple[str, str] | None:
    """Separa el comando y el resto. Ignora el sufijo ``@bot``."""
    linea = texto.strip()
    if not linea.startswith("/"):
        return None
    trozos = linea.split(maxsplit=1)
    nombre = trozos[0].split("@", 1)[0].casefold()
    resto = trozos[1].strip() if len(trozos) > 1 else ""
    if nombre not in {"/dia", "/habitos", "/memoria", "/olvida", "/exportar"}:
        return None
    return nombre, resto


