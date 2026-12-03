"""Modo agente: recibe una tarea en texto y devuelve un resultado JSON.

Es la entrada para la oficina de agentes (``aithea``)::

    python -m app.agente --usuario-id <UUID> "recuérdame llamar a mamá mañana a las 9"

Imprime una sola línea JSON::

    {"ok": true, "tarea": "...", "necesita_confirmacion": true,
     "motor": "reglas", "resultado": {...}}

Las operaciones que cambian datos piden confirmación. Esa confirmación la da
la persona usuaria, nunca otro agente: cuando diga que sí, la oficina repite la
misma tarea con ``--confirmar`` y Heimdall envía el «sí» en la misma llamada.

Si Ollama no responde, Heimdall sigue funcionando solo con sus reglas.

Con ``--solo-resumen`` el JSON no lleva ``resultado`` sino ``resumen``: un
texto con recuentos, fechas y el estado de la operación, sin títulos, nombres,
mensajes ni identificadores. Es lo que debe recibir un agente que no tiene por
qué ver los datos personales (por ejemplo, el ``secretario`` de la oficina).
"""

import argparse
import json
import os
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from app.chatbot import continuar_conversacion, procesar_turno
from app.composicion import crear_composicion
from app.database.connection import DEFAULT_DATABASE_PATH, sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.llm.configuracion import crear_motor
from app.llm.interfaz import MotorLLM
from app.llm.ollama import MotorOllama
from app.services.errores import UsuarioNoEncontrado

TITULO_POR_DEFECTO = "Oficina"
_SIN_INDICAR = object()


def ejecutar_tarea(
    tarea: str,
    usuario_id: UUID | str,
    *,
    database: str | Path = DEFAULT_DATABASE_PATH,
    confirmar: bool = False,
    titulo: str = TITULO_POR_DEFECTO,
    motor: MotorLLM | None | object = _SIN_INDICAR,
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    espera_ollama: float = 2.0,
    solo_resumen: bool = False,
) -> dict[str, object]:
    """Procesa una tarea y devuelve un diccionario serializable a JSON.

    Nunca lanza por errores esperables (usuario inexistente, configuración
    inválida, tarea vacía): los devuelve con ``ok: False``.

    Args:
        tarea: Petición en lenguaje natural.
        usuario_id: UUID de un usuario ya registrado.
        database: Ruta de la base SQLite.
        confirmar: Si la tarea pide confirmación, la confirma en la misma
            llamada. Solo debe usarse cuando la persona usuaria ya dijo que sí.
        titulo: Conversación donde se guardan las tareas de la oficina.
        motor: Motor LLM a usar; por defecto el de ``HEIMDALL_LLM``.
        reloj: Hora actual (para tests).
        espera_ollama: Segundos para comprobar que Ollama responde.
        solo_resumen: Sustituye ``resultado`` por ``resumen`` (sin datos
            personales).
    """
    tarea = (tarea or "").strip()
    base: dict[str, object] = {"tarea": tarea}
    if not tarea:
        return {**base, "ok": False, "error": "La tarea está vacía."}
    try:
        usuario = usuario_id if isinstance(usuario_id, UUID) else UUID(str(usuario_id))
    except ValueError:
        return {**base, "ok": False, "error": "El identificador de usuario no es un UUID."}
    try:
        motor_elegido = crear_motor() if motor is _SIN_INDICAR else motor
    except ValueError as error:
        return {**base, "ok": False, "error": f"Configuración del LLM inválida: {error}"}
    if isinstance(motor_elegido, MotorOllama) and not motor_elegido.disponible(
        espera_ollama
    ):
        motor_elegido = None  # Ollama no responde: se sigue solo con reglas
    base["motor"] = _describir_motor(motor_elegido)

    inicializar_base_datos(database)
    with sesion_sqlite(database) as conexion:
        aplicacion = crear_composicion(conexion, reloj=reloj, motor=motor_elegido)
        try:
            aplicacion.usuarios.obtener(usuario)
        except UsuarioNoEncontrado:
            return {**base, "ok": False, "error": "El usuario no existe."}
        conversacion = continuar_conversacion(aplicacion, usuario, titulo)
        salida, _ = procesar_turno(aplicacion, conexion, usuario, conversacion.id, tarea)
        confirmada = False
        if confirmar and _pide_confirmacion(salida):
            salida, _ = procesar_turno(
                aplicacion, conexion, usuario, conversacion.id, "sí"
            )
            confirmada = True
    pendiente = _pide_confirmacion(salida)
    respuesta = {
        **base,
        # ok: Heimdall entendió y no hubo error (una propuesta también cuenta).
        "ok": salida.get("ok") is True or pendiente,
        "necesita_confirmacion": pendiente,
        "confirmada": confirmada,
    }
    if solo_resumen:
        respuesta["resumen"] = resumir(salida, pendiente)
    else:
        respuesta["resultado"] = salida
    return respuesta


_FECHA_HORA = re.compile(r"\b\d{2}/\d{2}/\d{4}(?: \d{2}:\d{2})?\b|\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2})?")


def _plural(cantidad: int, singular: str, plural: str) -> str:
    return f"{cantidad} {singular if cantidad == 1 else plural}"


def _fechas(texto: str) -> str:
    """Solo las fechas y horas de un texto, sin el resto (que puede ser personal)."""
    encontradas = [f.replace("T", " ") for f in _FECHA_HORA.findall(texto)]
    return ", ".join(dict.fromkeys(encontradas))


def resumir(salida: dict[str, object], pendiente: bool = False) -> str:
    """Resume la salida de Heimdall sin títulos, nombres, mensajes ni UUID.

    Solo deja recuentos, fechas y horas, y el estado de la operación.
    """
    datos = salida.get("datos")
    if pendiente:
        texto = " ".join(
            t for t in (salida.get("datos"), salida.get("error")) if isinstance(t, str)
        )
        cuando = _fechas(texto)
        return "Propuesta pendiente de que la persona usuaria la confirme" + (
            f" ({cuando})." if cuando else "."
        )
    if salida.get("ok") is not True:
        error = salida.get("error")
        if isinstance(error, str) and error.startswith("No he podido interpretar"):
            return "Heimdall no ha entendido la petición."
        return "Heimdall no ha podido hacerlo (falta información o hubo un error)."
    if isinstance(datos, dict) and "dia" in datos:
        partes = [
            _plural(len(datos.get("eventos") or []), "evento", "eventos"),
            _plural(len(datos.get("recordatorios") or []), "recordatorio", "recordatorios"),
            _plural(
                len(datos.get("habitos_pendientes") or []),
                "hábito pendiente",
                "hábitos pendientes",
            ),
        ]
        return f"{datos['dia']}: " + ", ".join(partes) + "."
    if isinstance(datos, dict) and "programado_para" in datos:
        cuando = _fechas(str(datos["programado_para"]))
        return "Recordatorio guardado" + (f" para {cuando}." if cuando else ".")
    if isinstance(datos, list):
        return f"Hecho: {_plural(len(datos), 'elemento', 'elementos')}."
    return "Hecho."


# Frases con las que Heimdall cierra una propuesta que espera «sí» o «no».
_MARCAS_CONFIRMACION = ("Responde si para confirmar", "Responde «sí» o «no»")


def _pide_confirmacion(salida: dict[str, object]) -> bool:
    """Detecta si Heimdall dejó una operación pendiente de confirmar.

    Las propuestas del LLM llevan ``confirmacion_pendiente``; las de las reglas
    son texto que termina pidiendo «si» o «no».
    """
    if "confirmacion_pendiente" in salida:
        return True
    textos = [salida.get("datos"), salida.get("error")]
    datos = salida.get("datos")
    if isinstance(datos, dict):
        textos.append(datos.get("mensaje"))
    return any(
        isinstance(texto, str) and any(marca in texto for marca in _MARCAS_CONFIRMACION)
        for texto in textos
    )


def _describir_motor(motor: object) -> str:
    """Nombre corto del motor para el resultado, sin URLs ni credenciales."""
    if motor is None:
        return "reglas"
    if isinstance(motor, MotorOllama):
        return f"ollama:{motor.modelo}"
    return type(motor).__name__


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de ``python -m app.agente``."""
    parser = argparse.ArgumentParser(
        description="Heimdall en modo agente: una tarea en texto, un JSON de salida."
    )
    parser.add_argument("tarea", help="Petición en lenguaje natural.")
    parser.add_argument(
        "--usuario-id",
        default=os.getenv("HEIMDALL_USUARIO_ID"),
        help="UUID del usuario (o variable HEIMDALL_USUARIO_ID).",
    )
    parser.add_argument(
        "--database",
        default=os.getenv("HEIMDALL_DATABASE", str(DEFAULT_DATABASE_PATH)),
        help="Ruta de la base SQLite (o variable HEIMDALL_DATABASE).",
    )
    parser.add_argument("--titulo", default=TITULO_POR_DEFECTO)
    parser.add_argument(
        "--confirmar",
        action="store_true",
        help="Confirma la operación propuesta. Solo si la persona usuaria ya dijo que sí.",
    )
    parser.add_argument(
        "--solo-resumen",
        action="store_true",
        help="Devuelve un resumen sin datos personales en lugar del resultado completo.",
    )
    argumentos = parser.parse_args(argv)
    if not argumentos.usuario_id:
        parser.error("falta --usuario-id (o la variable HEIMDALL_USUARIO_ID)")
    resultado = ejecutar_tarea(
        argumentos.tarea,
        argumentos.usuario_id,
        database=argumentos.database,
        confirmar=argumentos.confirmar,
        titulo=argumentos.titulo,
        solo_resumen=argumentos.solo_resumen,
    )
    print(json.dumps(resultado, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
