"""Teclados de ``/menu`` y pantallas. Los datos del botón solo llevan prefijos conocidos."""

import re
from datetime import datetime
from uuid import UUID

from app.services.dia import texto_dia
from app.services.informe import texto_semana
from app.services.preferencias import TONOS, VOCES, nombre_bot

_CALLBACK = re.compile(r"^[A-Za-z0-9:_-]{1,64}$")
_PREFIJOS = {"menu", "hab", "aj", "chk"}
_HABITO = re.compile(r"^hab:[0-9a-f]{32}$")


def callback_valido(dato: object) -> bool:
    """True si el botón es corto y empieza por un prefijo de esta oficina."""
    if not isinstance(dato, str) or _CALLBACK.fullmatch(dato) is None:
        return False
    return dato.split(":", 1)[0] in _PREFIJOS


def teclado_menu() -> dict:
    """Las cinco secciones del menú."""
    return {
        "inline_keyboard": [
            [
                {"text": "Hoy", "callback_data": "menu:hoy"},
                {"text": "Mi semana", "callback_data": "menu:semana"},
            ],
            [
                {"text": "Hábitos", "callback_data": "menu:habitos"},
                {"text": "Objetivos", "callback_data": "menu:objetivos"},
            ],
            [{"text": "Ajustes", "callback_data": "menu:ajustes"}],
        ]
    }


class Menu:
    """Arma el texto de cada sección. Los servicios que falten se dicen en una línea."""

    def __init__(self, usuarios, dia=None, agenda=None, habitos=None, objetivos=None) -> None:
        self._usuarios = usuarios
        self._dia = dia
        self._agenda = agenda
        self._habitos = habitos
        self._objetivos = objetivos

    def abrir(self, usuario, ahora: datetime) -> tuple[str, dict]:
        """Pantalla inicial. ``ahora`` reserva el reloj para las secciones."""
        del ahora
        return f"{nombre_bot(usuario.preferencias)}. Elige una sección.", teclado_menu()

    def pulsar(self, usuario, dato: str, ahora: datetime) -> tuple[str, dict | None] | None:
        """Responde un botón de menú, hábito o ajuste. ``None`` si no es de aquí."""
        if not callback_valido(dato) or dato.startswith("chk:"):
            return None
        usuario = self._usuarios.obtener(usuario.id)
        if dato == "menu:raiz":
            return self.abrir(usuario, ahora)
        if dato == "menu:hoy":
            return self._hoy(usuario, ahora), teclado_menu()
        if dato == "menu:semana":
            return self._semana(usuario, ahora), teclado_menu()
        if dato == "menu:habitos":
            return self._habitos_texto(usuario)
        if dato == "menu:objetivos":
            return self._objetivos_texto(usuario), teclado_menu()
        if dato == "menu:ajustes":
            return self._ajustes(usuario)
        if _HABITO.fullmatch(dato):
            return self._marcar(usuario, dato.split(":", 1)[1])
        if dato == "aj:nombre":
            self._usuarios.cambiar_preferencia(usuario.id, "checkin_espera", "nombre")
            return "Escríbeme cómo quieres que se llame el bot (hasta 32 caracteres).", None
        if dato.startswith("aj:t:"):
            return self._tono(usuario.id, dato.removeprefix("aj:t:"))
        if dato.startswith("aj:ve:"):
            return self._voz_on(usuario.id, dato.removeprefix("aj:ve:"))
        if dato.startswith("aj:v:"):
            return self._voz(usuario.id, dato.removeprefix("aj:v:"))
        if dato.startswith("aj:hm:"):
            return self._hora(usuario.id, "checkin_manana_hora", dato.removeprefix("aj:hm:"), "mañana")
        if dato.startswith("aj:hn:"):
            return self._hora(usuario.id, "checkin_noche_hora", dato.removeprefix("aj:hn:"), "noche")
        return "Esa sección no está.", teclado_menu()

    def _hoy(self, usuario, ahora: datetime) -> str:
        local = ahora.astimezone(usuario.zona())
        lineas = [f"Hoy {local.date().isoformat()}"]
        if self._agenda is None:
            lineas.append("Agenda no disponible.")
        else:
            eventos = self._agenda.eventos_del_dia(usuario.id, local.date())
            if not eventos:
                lineas.append("Sin citas.")
            for evento in eventos:
                hora = evento.comienza.astimezone(usuario.zona()).strftime("%H:%M")
                lineas.append(f"• {hora} {evento.titulo}")
        if self._dia is None:
            lineas.append("Rejilla no disponible.")
        else:
            lineas.append(texto_dia(self._dia.ver(usuario.id, local.date().isoformat())))
        return "\n".join(lineas)

    def _semana(self, usuario, ahora: datetime) -> str:
        if self._dia is None or self._habitos is None:
            return "La semana no está disponible."
        return texto_semana(self._dia, self._habitos, usuario.id, ahora.astimezone(usuario.zona()))

    def _habitos_texto(self, usuario) -> tuple[str, dict]:
        if self._habitos is None:
            return "Hábitos no disponibles.", teclado_menu()
        activos = self._habitos.listar_habitos(usuario.id, solo_activos=True)
        if not activos:
            return "No hay hábitos activos.", teclado_menu()
        filas = []
        for habito in activos[:8]:
            filas.append(
                [{
                    "text": f"Hecho: {habito.nombre[:24]}",
                    "callback_data": f"hab:{habito.id.hex}",
                }]
            )
        filas.append([{"text": "Menú", "callback_data": "menu:raiz"}])
        lineas = ["Hábitos. Un toque los marca hechos."]
        lineas.extend(f"• {habito.nombre}" for habito in activos[:8])
        return "\n".join(lineas), {"inline_keyboard": filas}

    def _marcar(self, usuario, hex_id: str) -> tuple[str, dict]:
        if self._habitos is None:
            return "Hábitos no disponibles.", teclado_menu()
        for habito in self._habitos.listar_habitos(usuario.id, solo_activos=True):
            if habito.id.hex == hex_id:
                self._habitos.registrar_progreso(usuario.id, habito.id, 1.0)
                return f"Anotado: {habito.nombre}.", teclado_menu()
        return "No encuentro ese hábito.", teclado_menu()

    def _objetivos_texto(self, usuario) -> str:
        if self._objetivos is None:
            return "Objetivos no disponibles."
        lista = self._objetivos.listar_objetivos(usuario.id)
        if not lista:
            return "No hay objetivos."
        return "Objetivos:\n" + "\n".join(f"• {objetivo.nombre}" for objetivo in lista[:12])

    def _ajustes(self, usuario) -> tuple[str, dict]:
        prefs = usuario.preferencias
        tono = prefs.get("tono") if prefs.get("tono") in TONOS else "cercano"
        voz = prefs.get("voice_id") if prefs.get("voice_id") in VOCES else VOCES[0]
        activa = "sí" if prefs.get("voice_enabled") is True else "no"
        manana = prefs.get("checkin_manana_hora", 8)
        noche = prefs.get("checkin_noche_hora", 21)
        texto = (
            f"Ajustes de {nombre_bot(prefs)}.\n"
            f"Tono: {tono}. Voz: {voz} ({activa}).\n"
            f"Check-in mañana {manana} h, noche {noche} h."
        )
        filas = [
            [{"text": tono_nombre, "callback_data": f"aj:t:{tono_nombre}"} for tono_nombre in TONOS],
            [{"text": "Voz sí", "callback_data": "aj:ve:1"}, {"text": "Voz no", "callback_data": "aj:ve:0"}],
        ]
        filas.extend(
            [[{"text": voz_id.split("-")[1], "callback_data": f"aj:v:{voz_id}"}]]
            for voz_id in VOCES
        )
        filas.append(
            [{"text": f"Mañana {hora}", "callback_data": f"aj:hm:{hora}"} for hora in (7, 8, 9)]
        )
        filas.append(
            [{"text": f"Noche {hora}", "callback_data": f"aj:hn:{hora}"} for hora in (20, 21, 22)]
        )
        filas.append([{"text": "Nombre del bot", "callback_data": "aj:nombre"}])
        filas.append([{"text": "Menú", "callback_data": "menu:raiz"}])
        return texto, {"inline_keyboard": filas}

    def _tono(self, usuario_id: UUID, tono: str) -> tuple[str, dict]:
        if tono not in TONOS:
            return "Ese tono no está.", teclado_menu()
        self._usuarios.cambiar_preferencia(usuario_id, "tono", tono)
        return f"Tono: {tono}.", teclado_menu()

    def _voz_on(self, usuario_id: UUID, marca: str) -> tuple[str, dict]:
        if marca not in {"0", "1"}:
            return "No entiendo ese botón.", teclado_menu()
        self._usuarios.cambiar_preferencia(usuario_id, "voice_enabled", marca == "1")
        return ("Voz activada." if marca == "1" else "Voz apagada."), teclado_menu()

    def _voz(self, usuario_id: UUID, voz_id: str) -> tuple[str, dict]:
        if voz_id not in VOCES:
            return "Esa voz no está en la lista.", teclado_menu()
        self._usuarios.cambiar_preferencia(usuario_id, "voice_id", voz_id)
        return f"Voz: {voz_id}.", teclado_menu()

    def _hora(self, usuario_id: UUID, clave: str, texto: str, cual: str) -> tuple[str, dict]:
        if not texto.isdigit():
            return "Esa hora no vale.", teclado_menu()
        hora = int(texto)
        if hora < 0 or hora > 23:
            return "Esa hora no vale.", teclado_menu()
        self._usuarios.cambiar_preferencia(usuario_id, clave, hora)
        return f"Check-in de {cual}: {hora} h.", teclado_menu()
