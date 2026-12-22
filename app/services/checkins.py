"""Check-in de mañana y de noche. Una vez al día, y sin repetir lo ya anotado."""

from app.services.preferencias import nombre_valido

# Respuestas que cierran la pregunta del check-in sin anotar nada.
SALTAR = frozenset({"saltar", "salta", "omitir", "luego", "ahora no", "cancelar"})
_PUNTUACION = ".,;:!¡?¿ "


def _hora(valor: object, defecto: int) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int):
        return defecto
    if 0 <= valor <= 23:
        return valor
    return defecto


class Checkins:
    """Pregunta ánimo por la mañana y dos frases por la noche."""

    def __init__(self, usuarios, repositorio_dia) -> None:
        self._usuarios = usuarios
        self._dias = repositorio_dia

    def aviso_si_toca(self, usuario, ahora):
        """Texto y teclado si toca preguntar. ``None`` si hoy ya se preguntó."""
        local = ahora.astimezone(usuario.zona())
        fecha = local.date().isoformat()
        prefs = usuario.preferencias
        espera = str(prefs.get("checkin_espera") or "")
        manana = _hora(prefs.get("checkin_manana_hora"), 8)
        noche = _hora(prefs.get("checkin_noche_hora"), 21)
        if espera in {"animo", "energia"} and local.hour >= noche and prefs.get("checkin_noche_fecha") != fecha:
            espera = ""
        if espera:
            return None
        if local.hour >= manana and prefs.get("checkin_manana_fecha") != fecha:
            fila = self._fila(usuario.id, fecha)
            if fila is None or fila["animo"] is None:
                self._pref(usuario.id, "checkin_manana_fecha", fecha)
                self._pref(usuario.id, "checkin_espera", "animo")
                return "¿Cómo amaneces? Ánimo del 1 al 5.", teclado_animo()
            self._pref(usuario.id, "checkin_manana_fecha", fecha)
        if local.hour >= noche and prefs.get("checkin_noche_fecha") != fecha:
            fila = self._fila(usuario.id, fecha)
            resumen = "" if fila is None else str(fila["resumen"] or "")
            if not resumen.strip():
                self._pref(usuario.id, "checkin_noche_fecha", fecha)
                self._pref(usuario.id, "checkin_espera", "resumen")
                return "¿Cómo fue el día? Una frase (o «saltar»).", None
            self._pref(usuario.id, "checkin_noche_fecha", fecha)
        return None

    def boton(self, usuario, dato: str, ahora):
        """Responde ``chk:a:N`` o ``chk:e:N``."""
        usuario = self._usuarios.obtener(usuario.id)
        if dato.startswith("chk:a:"):
            return self._animo(usuario, dato.removeprefix("chk:a:"))
        if dato.startswith("chk:e:"):
            return self._energia(usuario, dato.removeprefix("chk:e:"), ahora)
        return "No entiendo ese botón.", None

    def texto(self, usuario, texto: str, ahora):
        """Si hay una pregunta abierta, guarda la frase y no llama al modelo."""
        usuario = self._usuarios.obtener(usuario.id)
        espera = str(usuario.preferencias.get("checkin_espera") or "")
        if espera not in {"resumen", "reflexion", "nombre"}:
            return None
        limpio = " ".join(texto.split())
        if limpio.startswith("/"):
            # Una orden (/menu, /dia…) cierra la pregunta abierta y sigue su camino normal: no se traga.
            self._pref(usuario.id, "checkin_espera", "")
            return None
        if espera != "nombre" and limpio.lower().strip(_PUNTUACION) in SALTAR:
            if espera == "reflexion":
                # La primera frase ya dada no se pierde: se guarda sin reflexión.
                fecha = ahora.astimezone(usuario.zona()).date().isoformat()
                resumen = str(usuario.preferencias.get("checkin_borrador_resumen") or "")
                if resumen:
                    self._guardar(usuario.id, fecha, resumen=resumen)
            self._pref(usuario.id, "checkin_espera", "")
            self._pref(usuario.id, "checkin_borrador_resumen", "")
            return "Vale, lo dejamos para otro día."
        if espera == "nombre":
            nombre = nombre_valido(texto)
            if nombre is None:
                return "El nombre del bot tiene que ir en una línea, de 1 a 32 caracteres."
            self._pref(usuario.id, "nombre_bot", nombre)
            self._pref(usuario.id, "checkin_espera", "")
            return f"A partir de ahora me llamo {nombre}."
        if not limpio or len(limpio) > 280:
            return "Escríbeme una frase de hasta 280 caracteres."
        if espera == "resumen":
            self._pref(usuario.id, "checkin_borrador_resumen", limpio)
            self._pref(usuario.id, "checkin_espera", "reflexion")
            return "¿Qué te llevas del día? Otra frase."
        fecha = ahora.astimezone(usuario.zona()).date().isoformat()
        usuario = self._usuarios.obtener(usuario.id)
        resumen = str(usuario.preferencias.get("checkin_borrador_resumen") or "")
        self._guardar(usuario.id, fecha, resumen=resumen, reflexion=limpio)
        self._pref(usuario.id, "checkin_espera", "")
        self._pref(usuario.id, "checkin_borrador_resumen", "")
        return "Queda anotado. Buenas noches."

    def _animo(self, usuario, texto: str):
        numero = _nota(texto)
        if numero is None:
            return "Elige un número del 1 al 5.", teclado_animo()
        self._pref(usuario.id, "checkin_animo", numero)
        self._pref(usuario.id, "checkin_espera", "energia")
        return "¿Y la energía, del 1 al 5?", teclado_energia()

    def _energia(self, usuario, texto: str, ahora):
        numero = _nota(texto)
        if numero is None:
            return "Elige un número del 1 al 5.", teclado_energia()
        usuario = self._usuarios.obtener(usuario.id)
        animo = usuario.preferencias.get("checkin_animo")
        if not isinstance(animo, int) or isinstance(animo, bool):
            self._pref(usuario.id, "checkin_espera", "animo")
            return "Primero el ánimo.", teclado_animo()
        fecha = ahora.astimezone(usuario.zona()).date().isoformat()
        fila = self._fila(usuario.id, fecha)
        if fila is not None and fila["animo"] is not None:
            self._pref(usuario.id, "checkin_espera", "")
            return "El ánimo de hoy ya estaba anotado.", None
        self._guardar(usuario.id, fecha, animo=animo, energia=numero)
        self._pref(usuario.id, "checkin_espera", "")
        self._pref(usuario.id, "checkin_animo", "")
        return "Anotado. Buen día.", None

    def _fila(self, usuario_id, fecha):
        obtener = getattr(self._dias, "obtener_dia", None)
        if obtener is None:
            return None
        return obtener(usuario_id, fecha)

    def _guardar(self, usuario_id, fecha, **cambios) -> None:
        fila = self._fila(usuario_id, fecha)
        actual = {
            "resumen": "" if fila is None else (fila["resumen"] or ""),
            "reflexion": "" if fila is None else (fila["reflexion"] or ""),
            "sueno_horas": None if fila is None else fila["sueno_horas"],
            "animo": None if fila is None else fila["animo"],
            "energia": None if fila is None else fila["energia"],
        }
        actual.update(cambios)
        self._dias.actualizar_resumen(
            usuario_id,
            fecha,
            actual["resumen"],
            actual["reflexion"],
            actual["sueno_horas"],
            actual["animo"],
            actual["energia"],
        )

    def _pref(self, usuario_id, clave: str, valor) -> None:
        self._usuarios.cambiar_preferencia(usuario_id, clave, valor)


def _nota(texto: str) -> int | None:
    if texto not in {"1", "2", "3", "4", "5"}:
        return None
    return int(texto)


def teclado_animo() -> dict:
    """Botones 1 a 5 para el ánimo de la mañana."""
    return _fila_numeros("chk:a:")


def teclado_energia() -> dict:
    """Botones 1 a 5 para la energía de la mañana."""
    return _fila_numeros("chk:e:")


def _fila_numeros(prefijo: str) -> dict:
    return {
        "inline_keyboard": [
            [{"text": str(n), "callback_data": f"{prefijo}{n}"} for n in range(1, 6)]
        ]
    }
