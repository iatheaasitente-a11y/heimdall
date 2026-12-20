"""Día en 24 celdas. No guarda nada si falta la confirmación."""

import re
from datetime import date, datetime
from uuid import UUID

from app.repositories.interfaces import RepositorioDia
from app.services.errores import ErrorDeServicio
from app.services.usuarios import ServicioUsuarios

_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class FechaDiaInvalida(ErrorDeServicio):
    """La fecha no tiene forma AAAA-MM-DD."""


class ServicioDia:
    """Consulta y anota el día de una persona."""

    def __init__(
        self,
        usuarios: ServicioUsuarios,
        repositorio: RepositorioDia,
    ) -> None:
        """Inyecta usuarios y el repositorio de celdas."""
        self._usuarios = usuarios
        self._repositorio = repositorio

    def ver(self, usuario_id: UUID, fecha: str) -> dict[str, object]:
        """Devuelve las 24 horas y los huecos de ese día.

        Raises:
            UsuarioNoEncontrado: Si el usuario no existe.
            FechaDiaInvalida: Si la fecha no es AAAA-MM-DD.
        """
        self._exigir(usuario_id, fecha)
        filas = self._repositorio.bloques(usuario_id, fecha)
        por_hora = {int(fila["hora"]): fila for fila in filas}
        horas = []
        huecos = []
        for hora in range(24):
            fila = por_hora.get(hora)
            if fila is None:
                huecos.append(hora)
                horas.append({"hora": hora, "actividad": None})
                continue
            horas.append(
                {
                    "hora": hora,
                    "actividad": fila["actividad"],
                    "categoria": fila["categoria"],
                    "animo": fila["animo"],
                    "energia": fila["energia"],
                    "nota": fila["nota"],
                    "origen": fila["origen"],
                }
            )
        return {"fecha": fecha, "horas": horas, "huecos": huecos}

    def anotar(
        self,
        usuario_id: UUID,
        fecha: str,
        hora: int,
        actividad: str,
        categoria: str = "",
        animo: int | None = None,
        energia: int | None = None,
        nota: str = "",
        origen: str = "texto",
        confirmar: bool = False,
    ) -> dict[str, object]:
        """Anota una celda solo si ``confirmar`` es verdadero.

        Sin confirmación devuelve una pregunta de una línea y no escribe.
        """
        self._exigir(usuario_id, fecha)
        if not confirmar:
            return {
                "confirmacion": (
                    f"¿Anoto a las {hora}: {actividad.strip()}? Responde sí o no."
                )
            }
        self._repositorio.anotar_bloque(
            usuario_id,
            fecha,
            hora,
            actividad.strip(),
            categoria.strip(),
            animo,
            energia,
            nota.strip(),
            origen,
        )
        return {"fecha": fecha, "hora": hora, "actividad": actividad.strip()}

    def aviso_nocturno(self, usuario_id: UUID, ahora: datetime) -> str | None:
        """Texto suave si hay huecos, es de noche y no se avisó hoy.

        Respeta ``no_molestar_desde`` y ``no_molestar_hasta`` (horas 0–23).
        Por defecto no molesta de 23 a 8. No escribe la preferencia: quien
        envía el aviso la marca después.
        """
        usuario = self._usuarios.obtener(usuario_id)
        local = ahora.astimezone(usuario.zona())
        if usuario.preferencias.get("aviso_dia") == local.date().isoformat():
            return None
        desde = _hora_preferida(usuario.preferencias.get("no_molestar_desde"), 23)
        hasta = _hora_preferida(usuario.preferencias.get("no_molestar_hasta"), 8)
        if local.hour < 20 or _en_silencio(local.hour, desde, hasta):
            return None
        huecos = self.ver(usuario_id, local.date().isoformat())["huecos"]
        if not huecos:
            return None
        return (
            "Quedan huecos en el día. Si quieres, los anotamos: "
            "dime la hora y qué estabas haciendo, o usa /dia."
        )

    def _exigir(self, usuario_id: UUID, fecha: str) -> None:
        self._usuarios.obtener(usuario_id)
        if not isinstance(fecha, str) or _FECHA.fullmatch(fecha) is None:
            raise FechaDiaInvalida("La fecha del día debe ser AAAA-MM-DD.")
        try:
            date.fromisoformat(fecha)
        except ValueError as error:
            raise FechaDiaInvalida("La fecha del día debe ser AAAA-MM-DD.") from error


def texto_dia(vista: dict[str, object]) -> str:
    """Resume celdas y huecos en texto."""
    lineas = [f"Día {vista['fecha']}"]
    horas = vista["horas"]
    if not isinstance(horas, list):
        raise FechaDiaInvalida("El día no tiene celdas.")
    for celda in horas:
        hora = int(celda["hora"])
        actividad = celda.get("actividad")
        if actividad:
            lineas.append(f"{hora:02d} {actividad}")
        else:
            lineas.append(f"{hora:02d} —")
    huecos = vista["huecos"]
    lineas.append(f"Huecos: {len(huecos)}")
    return "\n".join(lineas)


def _hora_preferida(valor: object, defecto: int) -> int:
    """Acepta una hora entera; si no, el defecto."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        return defecto
    if 0 <= valor <= 23:
        return valor
    return defecto


def _en_silencio(hora: int, desde: int, hasta: int) -> bool:
    """Indica si ``hora`` cae en el intervalo de no molestar."""
    if desde == hasta:
        return False
    if desde > hasta:
        return hora >= desde or hora < hasta
    return desde <= hora < hasta
