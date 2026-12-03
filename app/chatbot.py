"""Chatbot sencillo de terminal, ejecutable con ``python -m app.chatbot``."""

import argparse
import json
import logging
import sqlite3
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from app.composicion import crear_composicion
from app.database.connection import DEFAULT_DATABASE_PATH, sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.domain.message import RolMensaje
from app.llm.configuracion import crear_motor
from app.llm.ollama import MotorOllama

_REGISTRO = logging.getLogger(__name__)


def _lector(mensajes: list[str] | None) -> Callable[[], str | None]:
    """Devuelve la fuente de turnos: el teclado o una lista fija de mensajes.

    La función devuelta entrega el texto de cada turno o ``None`` al terminar.
    """
    if mensajes is None:

        def leer_teclado() -> str | None:
            try:
                return input("Tú: ").strip()
            except EOFError:
                return None

        return leer_teclado
    pendientes = [mensaje.strip() for mensaje in reversed(mensajes)]
    return lambda: pendientes.pop() if pendientes else None


def _conversacion(aplicacion, usuario_id: UUID, argumentos: argparse.Namespace):
    """Inicia la conversación o, con ``--mensaje``, continúa la última activa."""
    if argumentos.mensaje is None:
        return aplicacion.conversaciones.iniciar_conversacion(
            usuario_id, argumentos.titulo or "Conversación de terminal"
        )
    return continuar_conversacion(
        aplicacion, usuario_id, argumentos.titulo or "Mensajes sueltos"
    )


def continuar_conversacion(aplicacion, usuario_id: UUID, titulo: str):
    """Devuelve la última conversación activa con ese título o crea una."""
    for conversacion in aplicacion.conversaciones.listar_conversaciones(
        usuario_id, solo_activas=True
    ):
        if conversacion.titulo == titulo:
            return conversacion
    return aplicacion.conversaciones.iniciar_conversacion(usuario_id, titulo)


def procesar_turno(
    aplicacion,
    conexion,
    usuario_id: UUID,
    conversacion_id: UUID,
    texto: str,
) -> tuple[dict[str, object], bool]:
    """Guarda el mensaje, lo procesa y guarda la respuesta en una transacción.

    Devuelve la salida del turno y si la respuesta quedó guardada. Un fallo
    interno no se propaga: se revierte el turno y se devuelve un error genérico.
    """
    aplicacion.conversaciones.agregar_mensaje(
        usuario_id,
        conversacion_id,
        RolMensaje.USUARIO,
        texto,
    )
    conexion.commit()
    try:
        conexion.execute("BEGIN IMMEDIATE")
        historial = aplicacion.conversaciones.historial_para_modelo(
            usuario_id,
            conversacion_id,
        )
        resultado = aplicacion.router.procesar(
            usuario_id,
            conversacion_id,
            texto,
            historial,
        )
        salida = resultado or {
            "ok": False,
            "error": "No he podido interpretar la solicitud.",
        }
        aplicacion.conversaciones.agregar_mensaje(
            usuario_id,
            conversacion_id,
            RolMensaje.ASISTENTE,
            json.dumps(salida, ensure_ascii=False),
            {"resultado": salida},
        )
        conexion.commit()
        return salida, True
    except (sqlite3.Error, OSError, TypeError):
        try:
            conexion.rollback()
        except (sqlite3.Error, OSError):
            _REGISTRO.exception("No se pudo revertir la transacción del turno.")
        _REGISTRO.exception("Fallo inesperado al procesar un turno.")
    salida = {
        "ok": False,
        "error": "No se pudo completar la solicitud por un error interno.",
    }
    try:
        aplicacion.conversaciones.agregar_mensaje(
            usuario_id,
            conversacion_id,
            RolMensaje.ASISTENTE,
            json.dumps(salida, ensure_ascii=False),
            {"resultado": salida},
        )
        conexion.commit()
    except (sqlite3.Error, OSError, TypeError):
        _REGISTRO.exception("No se pudo guardar la respuesta del turno.")
        return salida, False
    return salida, True


def main() -> None:
    """Inicia una conversación por terminal sobre la base SQLite local."""
    parser = argparse.ArgumentParser(description="Chatbot personal de Heimdall.")
    parser.add_argument(
        "--database",
        default=str(DEFAULT_DATABASE_PATH),
        help="Ruta de la base de datos SQLite.",
    )
    parser.add_argument(
        "--usuario-id",
        help="UUID de un usuario existente; sin él se registra uno nuevo.",
    )
    parser.add_argument("--nombre", default="Usuario", help="Nombre del usuario nuevo.")
    parser.add_argument(
        "--titulo",
        help=(
            "Título de la conversación. Por defecto «Conversación de terminal» "
            "(interactivo) o «Mensajes sueltos» (con --mensaje)."
        ),
    )
    parser.add_argument(
        "--mensaje",
        action="append",
        help=(
            "Procesa este mensaje, imprime la respuesta JSON (una línea) y termina, "
            "para usar Heimdall desde otros programas. Requiere --usuario-id. "
            "Se puede repetir: las confirmaciones pendientes viven en memoria, así "
            "que «sí» debe ir en la misma llamada (--mensaje '...' --mensaje sí). "
            "Continúa la última conversación activa con el mismo título."
        ),
    )
    argumentos = parser.parse_args()
    if argumentos.mensaje is not None and not argumentos.usuario_id:
        parser.error("--mensaje requiere --usuario-id")
    inicializar_base_datos(argumentos.database)
    with sesion_sqlite(argumentos.database) as conexion:
        motor = crear_motor()
        aplicacion = crear_composicion(
            conexion,
            reloj=lambda: datetime.now(UTC),
            motor=motor,
        )
        if isinstance(motor, MotorOllama):
            try:
                motor.calentar()
            except OSError as error:
                print(
                    f"Aviso: no se pudo precalentar Ollama ({error}); "
                    "se continuará con las reglas.",
                    file=sys.stderr,
                )
        if argumentos.usuario_id:
            usuario_id = UUID(argumentos.usuario_id)
            aplicacion.usuarios.obtener(usuario_id)
        else:
            usuario_id = aplicacion.usuarios.registrar(argumentos.nombre).id
            print(f"Usuario creado: {usuario_id}")
        conversacion = _conversacion(aplicacion, usuario_id, argumentos)
        if argumentos.mensaje is None:
            print("Escribe /salir para terminar.")
        leer = _lector(argumentos.mensaje)
        while True:
            texto = leer()
            if texto is None:
                break
            if texto.casefold() in {"/salir", "/exit"}:
                break
            if not texto:
                continue
            salida, guardada = procesar_turno(
                aplicacion, conexion, usuario_id, conversacion.id, texto
            )
            print(json.dumps(salida, ensure_ascii=False))
            if not guardada:
                print(
                    "Aviso: el mensaje del usuario quedó guardado, "
                    "pero no se pudo guardar la respuesta.",
                    file=sys.stderr,
                )
                break


if __name__ == "__main__":
    main()
