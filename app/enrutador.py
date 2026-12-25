"""Abre la SQLite del chat que escribe y la cierra antes de pasar al siguiente."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from app.aislamiento import (
    ErrorAislamiento,
    cargar_roles,
    oficina_permitida,
    raiz_datos,
    ruta_base,
)
from app.composicion import Composicion, crear_composicion
from app.database.connection import sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.tools.oficina_puente import oficina_activada


@dataclass
class SesionAislada:
    """Una conexión, un usuario y las herramientas que le corresponden."""

    ruta: Path
    conexion: sqlite3.Connection
    usuario_id: UUID
    composicion: Composicion


class EnrutadorUsuarios:
    """Cada ``telegram_id`` tiene su fichero. Dos sesiones no comparten conexión."""

    def __init__(
        self,
        entorno: Mapping[str, str],
        roles: Mapping[str, str] | None = None,
    ) -> None:
        self.entorno = dict(entorno)
        self.roles = dict(roles or {})

    @classmethod
    def desde_entorno(
        cls,
        entorno: Mapping[str, str] | None = None,
    ) -> EnrutadorUsuarios:
        """El RBAC sale de ``HEIMDALL_RBAC`` (fichero local, fuera del repo)."""
        valores = os.environ if entorno is None else entorno
        return cls(valores, cargar_roles(valores.get("HEIMDALL_RBAC", "").strip() or None))

    def permite_oficina(self, telegram_id: str) -> bool:
        """Admin y bandera. Un personal no entra aunque la bandera esté a 1."""
        return oficina_permitida(
            telegram_id,
            self.roles,
            bandera=oficina_activada(self.entorno),
        )

    def ruta(self, telegram_id: str) -> Path:
        return ruta_base(telegram_id, self.entorno)

    def ruta_poller(self) -> Path:
        """Base vacía del long polling. No vive dentro de ``usuarios/``."""
        return raiz_datos(self.entorno) / "poller.sqlite"

    @contextmanager
    def sesion(
        self,
        telegram_id: str,
        *,
        reloj: Callable[[], datetime] | None = None,
        motor: object = None,
    ) -> Iterator[SesionAislada]:
        """Crea la base si falta, asegura un usuario local y la cierra al salir."""
        ruta = self.ruta(telegram_id)
        inicializar_base_datos(ruta)
        marca = reloj or (lambda: datetime.now(UTC))
        with sesion_sqlite(ruta) as conexion:
            composicion = crear_composicion(
                conexion,
                reloj=marca,
                motor=motor,
                oficina=self.permite_oficina(telegram_id),
            )
            fila = conexion.execute("SELECT id FROM usuarios LIMIT 1").fetchone()
            if fila is None:
                usuario_id = composicion.usuarios.registrar("persona").id
            else:
                usuario_id = UUID(str(fila["id"]))
            yield SesionAislada(ruta, conexion, usuario_id, composicion)

    def anotar(self, telegram_id: str, texto: str) -> None:
        """Guarda un texto solo en la base de ese usuario."""
        with self.sesion(telegram_id) as ctx:
            ctx.composicion.memorias.guardar(
                ctx.usuario_id,
                "semantica",
                texto,
                confirmar=True,
            )

    def textos(self, telegram_id: str) -> list[str]:
        """Lee las memorias de ese usuario y de ningún otro."""
        with self.sesion(telegram_id) as ctx:
            filas = ctx.conexion.execute("SELECT texto FROM memorias").fetchall()
            return [str(fila["texto"]) for fila in filas]

    def nombres_herramientas(self, telegram_id: str) -> set[str]:
        with self.sesion(telegram_id) as ctx:
            return {item.nombre for item in ctx.composicion.herramientas.listar()}


def modo_unificado(entorno: Mapping[str, str] | None = None) -> bool:
    """El bot de una sola base sigue igual mientras estas variables no estén."""
    valores = os.environ if entorno is None else entorno
    return any(
        valores.get(clave, "").strip()
        for clave in ("HEIMDALL_DATOS", "HEIMDALL_ENTORNO", "HEIMDALL_RBAC")
    )


def chat_de_actualizacion(actualizacion: Mapping[str, object]) -> str | None:
    """Identificador del chat, o None si el aviso no trae un chat privado."""
    mensaje = actualizacion.get("message")
    if not isinstance(mensaje, dict):
        consulta = actualizacion.get("callback_query")
        if isinstance(consulta, dict):
            mensaje = consulta.get("message")
    if not isinstance(mensaje, dict):
        return None
    chat = mensaje.get("chat")
    if not isinstance(chat, dict) or chat.get("type") not in (None, "private"):
        return None
    valor = chat.get("id")
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        return None
    return str(valor)


__all__ = [
    "EnrutadorUsuarios",
    "ErrorAislamiento",
    "SesionAislada",
    "chat_de_actualizacion",
    "modo_unificado",
]
