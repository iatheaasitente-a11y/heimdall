"""Arranque del bot de Telegram, ejecutable con ``python -m app.bot_telegram``.

Todo se lee del entorno; el repo no guarda tokens ni identificadores:

- ``TELEGRAM_BOT_TOKEN``: token del bot (de @BotFather).
- ``TELEGRAM_CHAT_ID``: ID numérico de tu chat privado (o varios, separados
  por comas).
- ``HEIMDALL_USUARIO_ID``: UUID del usuario de Heimdall al que se asocian
  esos chats.
- ``HEIMDALL_DATABASE`` (opcional): base SQLite, por defecto
  ``data/heimdall.sqlite3``.
- ``HEIMDALL_LLM`` / ``HEIMDALL_OLLAMA_URL`` (opcional): motor de lenguaje. Si
  Ollama no responde al arrancar, el motor sigue vivo y se reintenta en cada
  turno. Solo se degrada el turno en el que fallen el principal y el respaldo.
- ``HEIMDALL_VOZ_URL`` (opcional, P95): servicio de voz local (``http://voz:8770``).
  Con él, entiende notas de voz y contesta también con voz; sin él, solo texto.

Responde a los mensajes y envía los recordatorios cuando toca. Se detiene con
Ctrl+C.
"""

import logging
import os
import sys
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from uuid import UUID

from app.composicion import crear_composicion
from app.database.connection import DEFAULT_DATABASE_PATH, sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.enrutador import EnrutadorUsuarios, chat_de_actualizacion, modo_unificado
from app.llm.configuracion import crear_motor
from app.services.errores import UsuarioNoEncontrado
from app.telegram.conector import ConectorTelegram, _validar_update_id
from app.telegram.configuracion import ConfiguracionTelegram
from app.telegram.voz import ClienteVoz

_REGISTRO = logging.getLogger(__name__)

ESPERA_LARGA = 25  # segundos de long polling de getUpdates
TIMEOUT_HTTP = 35.0
_ESCALONES_CORTE = (2.0, 4.0, 8.0, 16.0, 30.0)


class EsperaTrasCorte:
    """Espera 2, 4, 8, 16 y 30 segundos. Vuelve a 2 tras un ciclo sano."""

    def __init__(self) -> None:
        """Empieza por el primer escalón."""
        self._indice = 0

    def siguiente(self) -> float:
        """Devuelve la pausa actual y avanza, sin pasar de 30 segundos."""
        espera = _ESCALONES_CORTE[min(self._indice, len(_ESCALONES_CORTE) - 1)]
        self._indice += 1
        return espera

    def reiniciar(self) -> None:
        """El siguiente corte vuelve a esperar 2 segundos."""
        self._indice = 0


class ErrorArranque(Exception):
    """Falta configuración para arrancar el bot."""


def leer_configuracion(
    entorno: Mapping[str, str] | None = None,
) -> tuple[ConfiguracionTelegram, UUID, str]:
    """Lee la configuración de Telegram, el usuario y la base de datos.

    Raises:
        ErrorArranque: Si falta el token, los chats o el usuario.
    """
    valores = os.environ if entorno is None else entorno
    configuracion = ConfiguracionTelegram.desde_entorno(valores)
    if not configuracion.token:
        raise ErrorArranque("Falta la variable TELEGRAM_BOT_TOKEN.")
    if not configuracion.chat_ids:
        raise ErrorArranque("Falta la variable TELEGRAM_CHAT_ID (ID numérico de tu chat).")
    texto_usuario = valores.get("HEIMDALL_USUARIO_ID", "").strip()
    if not texto_usuario:
        raise ErrorArranque("Falta la variable HEIMDALL_USUARIO_ID.")
    try:
        usuario_id = UUID(texto_usuario)
    except ValueError as error:
        raise ErrorArranque("HEIMDALL_USUARIO_ID no es un UUID válido.") from error
    database = valores.get("HEIMDALL_DATABASE", "").strip() or str(DEFAULT_DATABASE_PATH)
    return configuracion, usuario_id, database


def _una_vuelta() -> Callable[[], bool]:
    """Parada para ``ejecutar`` que permite exactamente una consulta."""
    llamadas = 0

    def detener() -> bool:
        nonlocal llamadas
        llamadas += 1
        return llamadas > 1

    return detener


def ejecutar_bot(
    configuracion: ConfiguracionTelegram,
    usuario_id: UUID,
    database: str,
    *,
    motor: object = None,
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    vueltas: int | None = None,
    transporte=None,
    voz: ClienteVoz | None = None,
    pausar: Callable[[float], None] = time.sleep,
    espera: int = ESPERA_LARGA,
) -> None:
    """Atiende Telegram: envía recordatorios vencidos y procesa mensajes.

    Con ``vueltas`` se limita el número de ciclos (para tests); sin él sigue
    hasta Ctrl+C.

    Raises:
        ErrorArranque: Si el usuario no existe en la base de datos.
    """
    inicializar_base_datos(database)
    with sesion_sqlite(database) as conexion:
        aplicacion = crear_composicion(conexion, reloj=reloj, motor=motor)
        try:
            aplicacion.usuarios.obtener(usuario_id)
        except UsuarioNoEncontrado as error:
            raise ErrorArranque(
                "HEIMDALL_USUARIO_ID no corresponde a ningún usuario de esta base de datos."
            ) from error
        espera_corte = EsperaTrasCorte()
        conector = ConectorTelegram(
            configuracion,
            {chat_id: usuario_id for chat_id in configuracion.chat_ids},
            aplicacion.usuarios,
            aplicacion.conversaciones,
            aplicacion.router,
            confirmar=conexion.commit,
            revertir=conexion.rollback,
            pausar_error=lambda: pausar(espera_corte.siguiente()),
            recordatorios=aplicacion.recordatorios,
            transporte=transporte,
            voz=voz,
            avisar_sano=espera_corte.reiniciar,
            agenda=aplicacion.agenda,
            habitos=aplicacion.habitos,
            objetivos=aplicacion.objetivos,
            dia=aplicacion.dia,
            repositorio_dia=aplicacion.repositorio_dia,
            reloj=reloj,
        )
        hechas = 0
        while vueltas is None or hechas < vueltas:
            try:
                conector.enviar_recordatorios_vencidos(TIMEOUT_HTTP)
                conexion.commit()
            except Exception as error:  # noqa: BLE001 - el bot no debe caerse
                conexion.rollback()
                _REGISTRO.error("Fallo al enviar recordatorios: %s", type(error).__name__)
                pausar(espera_corte.siguiente())
            try:
                nota = aplicacion.dia.aviso_nocturno(usuario_id, reloj())
                if nota and conector.enviar_nota(nota, TIMEOUT_HTTP):
                    zona = aplicacion.usuarios.obtener(usuario_id).zona()
                    aplicacion.usuarios.cambiar_preferencia(
                        usuario_id,
                        "aviso_dia",
                        reloj().astimezone(zona).date().isoformat(),
                    )
                    conexion.commit()
            except Exception as error:  # noqa: BLE001 - el aviso no debe tumbar el bot
                conexion.rollback()
                _REGISTRO.error("Fallo al avisar huecos del día: %s", type(error).__name__)
            conector.ejecutar(espera, TIMEOUT_HTTP, _una_vuelta())
            hechas += 1


def _montar_conector(
    conexion,
    aplicacion,
    configuracion: ConfiguracionTelegram,
    usuario_id: UUID,
    *,
    reloj: Callable[[], datetime],
    transporte,
    voz: ClienteVoz | None,
    pausar: Callable[[float], None],
    espera_corte: EsperaTrasCorte,
):
    """Un conector atado a una sola base y a un solo chat."""
    return ConectorTelegram(
        configuracion,
        {chat_id: usuario_id for chat_id in configuracion.chat_ids},
        aplicacion.usuarios,
        aplicacion.conversaciones,
        aplicacion.router,
        confirmar=conexion.commit,
        revertir=conexion.rollback,
        pausar_error=lambda: pausar(espera_corte.siguiente()),
        recordatorios=aplicacion.recordatorios,
        transporte=transporte,
        voz=voz,
        avisar_sano=espera_corte.reiniciar,
        agenda=aplicacion.agenda,
        habitos=aplicacion.habitos,
        objetivos=aplicacion.objetivos,
        dia=aplicacion.dia,
        repositorio_dia=aplicacion.repositorio_dia,
        reloj=reloj,
    )


def ejecutar_unificado(
    configuracion: ConfiguracionTelegram,
    enrutador: EnrutadorUsuarios,
    *,
    motor: object = None,
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    vueltas: int | None = None,
    transporte=None,
    voz: ClienteVoz | None = None,
    pausar: Callable[[float], None] = time.sleep,
    espera: int = ESPERA_LARGA,
) -> None:
    """Long polling único. Cada aviso abre solo la base de ese chat y la cierra.

    Un chat que no está en la lista permitida no crea carpeta ni base.
    """
    inicializar_base_datos(enrutador.ruta_poller())
    with sesion_sqlite(enrutador.ruta_poller()) as conexion_poller:
        poller_app = crear_composicion(
            conexion_poller, reloj=reloj, motor=motor, oficina=False
        )
        fila = conexion_poller.execute("SELECT id FROM usuarios LIMIT 1").fetchone()
        if fila is None:
            poller_id = poller_app.usuarios.registrar("poller").id
            conexion_poller.commit()
        else:
            poller_id = UUID(str(fila["id"]))
        espera_corte = EsperaTrasCorte()
        poller = _montar_conector(
            conexion_poller,
            poller_app,
            configuracion,
            poller_id,
            reloj=reloj,
            transporte=transporte,
            voz=voz,
            pausar=pausar,
            espera_corte=espera_corte,
        )
        hechas = 0
        while vueltas is None or hechas < vueltas:
            try:
                actualizaciones = poller.obtener_actualizaciones(espera, TIMEOUT_HTTP)
            except Exception as error:  # noqa: BLE001 - un corte no tumba el bucle
                _REGISTRO.error("Fallo al leer Telegram: %s", type(error).__name__)
                pausar(espera_corte.siguiente())
                hechas += 1
                continue
            for actualizacion in actualizaciones:
                try:
                    update_id = _validar_update_id(actualizacion)
                    _despachar_actualizacion(
                        actualizacion,
                        configuracion,
                        enrutador,
                        motor=motor,
                        reloj=reloj,
                        transporte=transporte,
                        voz=voz,
                        pausar=pausar,
                        espera_corte=espera_corte,
                    )
                except Exception as error:  # noqa: BLE001 - un aviso no tumba el bucle
                    _REGISTRO.error("Fallo al atender un chat: %s", type(error).__name__)
                    pausar(espera_corte.siguiente())
                    break
                poller._offset = max(poller._offset or 0, update_id + 1)
            hechas += 1


def _despachar_actualizacion(
    actualizacion: Mapping[str, object],
    configuracion: ConfiguracionTelegram,
    enrutador: EnrutadorUsuarios,
    *,
    motor: object,
    reloj: Callable[[], datetime],
    transporte,
    voz: ClienteVoz | None,
    pausar: Callable[[float], None],
    espera_corte: EsperaTrasCorte,
) -> None:
    """Abre la base del chat del aviso. Si el chat no está permitido, no abre nada."""
    chat_id = chat_de_actualizacion(actualizacion)
    if chat_id is None or chat_id not in configuracion.chat_ids:
        return
    propia = ConfiguracionTelegram(configuracion.token, frozenset({chat_id}))
    with enrutador.sesion(chat_id, reloj=reloj, motor=motor) as ctx:
        conector = _montar_conector(
            ctx.conexion,
            ctx.composicion,
            propia,
            ctx.usuario_id,
            reloj=reloj,
            transporte=transporte,
            voz=voz,
            pausar=pausar,
            espera_corte=espera_corte,
        )
        conector.procesar_actualizacion(actualizacion, TIMEOUT_HTTP)
        conector.enviar_recordatorios_vencidos(TIMEOUT_HTTP)


def _elegir_motor():
    """Motor configurado. Un fallo al arrancar no lo descarta.

    ``None`` solo si el lenguaje está apagado. Si Ollama no contesta en ese
    segundo, el mismo motor se reintenta en cada turno.
    """
    motor = crear_motor()
    if motor is None:
        return None
    disponible = getattr(motor, "disponible", None)
    if not callable(disponible):
        return motor
    try:
        vivo = bool(disponible())
    except (OSError, ValueError):
        vivo = False
    if not vivo:
        print(
            "Aviso: Ollama no responde al arrancar; se reintentará en cada turno.",
            file=sys.stderr,
        )
    return motor


def main() -> int:
    """Punto de entrada de ``python -m app.bot_telegram``."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        if modo_unificado():
            configuracion = ConfiguracionTelegram.desde_entorno()
            if not configuracion.habilitada:
                raise ErrorArranque("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
            enrutador = EnrutadorUsuarios.desde_entorno()
            motor = _elegir_motor()
        else:
            configuracion, usuario_id, database = leer_configuracion()
            motor = _elegir_motor()
    except (ErrorArranque, ValueError) as error:
        print(f"No se puede arrancar Heimdall en Telegram: {error}", file=sys.stderr)
        return 2
    if modo_unificado():
        print("Heimdall unificado: cada chat abre solo su base. Ctrl+C para parar.")
        try:
            ejecutar_unificado(
                configuracion,
                enrutador,
                motor=motor,
                voz=ClienteVoz.desde_entorno(),
            )
        except KeyboardInterrupt:
            print("Heimdall detenido.")
        return 0
    print("Heimdall escuchando en Telegram. Ctrl+C para parar.")
    try:
        ejecutar_bot(configuracion, usuario_id, database, motor=motor, voz=ClienteVoz.desde_entorno())
    except ErrorArranque as error:
        print(f"No se puede arrancar Heimdall en Telegram: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Heimdall detenido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
