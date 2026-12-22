"""Conector de texto (y notas de voz, P95) con Telegram Bot API y transporte inyectable."""

import json
import logging
import math
import os
import re
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from typing import Protocol
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.agents.router import Router
from app.domain.message import Conversacion, RolMensaje
from app.domain.relations import ROLES_MODELO
from app.services.checkins import Checkins
from app.services.conversaciones import ServicioConversaciones
from app.services.metricas_privadas import EmisorMetricas
from app.services.recordatorios import ServicioRecordatorios
from app.services.usuarios import ServicioUsuarios
from app.telegram.configuracion import ConfiguracionTelegram, normalizar_chat_id
from app.telegram.menu import Menu, callback_valido
from app.telegram.voz import MAX_AUDIO, MAX_SEGUNDOS, ClienteVoz, ErrorVoz

_LOG = logging.getLogger(__name__)
_MAX_CARACTERES = 4096
_PREFERENCIA_ZONA_CONFIRMADA = "telegram_zona_confirmada"
_METADATO_PENDIENTE_ZONA = "telegram_solicitud_pendiente_zona"
_METADATO_CONFIGURACION = "telegram_configuracion"
_UUID_TEXTO = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_CLAVES_ENVOLTORIO = {"mensaje", "respuesta", "confirmacion", "aviso", "texto"}
_PREFIJO_TECNICO = re.compile(
    r"(?im)^[ \t]*(?:mensaje|respuesta|confirmacion|aviso|texto)[ \t]*:[ \t]*"
)
_ETAPA_METRICA = {
    "recordatorio": "recordatorio",
    "recordatorios": "recordatorio",
    "consulta": "consulta",
    "actualización": "actualizacion",
    "reversión": "reversion",
    "checkin": "checkin",
    "metricas": "metricas",
}
Transporte = Callable[[Request, float], bytes]
SIN_VOZ = "🎙️ Las notas de voz aún no están activas. Escríbemelo, por favor."
NO_TE_ENTIENDO = "🎙️ No he podido entender la nota de voz ({motivo}). ¿Me lo escribes?"


class ErrorHTTPTelegram(OSError):
    """Telegram contestó con un código HTTP de error. Solo guarda el código, nunca la URL."""

    def __init__(self, codigo: int) -> None:
        super().__init__(f"HTTP {codigo}")
        self.codigo = codigo


class ErrorTelegram(Exception):
    """Error de protocolo Telegram redactado sin credenciales."""


class Parada(Protocol):
    """Predicado que termina el ciclo de long polling."""

    def __call__(self) -> bool: ...


class ConectorTelegram:
    """Procesa mensajes de chats permitidos por el mismo router del teclado."""

    def __init__(
        self,
        configuracion: ConfiguracionTelegram,
        chat_a_usuario: Mapping[str, UUID | str],
        usuarios: ServicioUsuarios,
        conversaciones: ServicioConversaciones,
        router: Router,
        *,
        confirmar: Callable[[], None],
        revertir: Callable[[], None],
        pausar_error: Callable[[], None],
        recordatorios: ServicioRecordatorios | None = None,
        transporte: Transporte | None = None,
        voz: ClienteVoz | None = None,
        avisar_sano: Callable[[], None] | None = None,
        agenda=None,
        habitos=None,
        objetivos=None,
        dia=None,
        repositorio_dia=None,
        reloj: Callable[[], datetime] | None = None,
        metricas: EmisorMetricas | None = None,
    ) -> None:
        """Inyecta configuración, servicios y ciclo transaccional por actualización.

        Raises:
            ValueError: Si el mapeo contiene un ID de chat o UUID inválido.
        """
        self._configuracion = configuracion
        self._chat_a_usuario: dict[str, UUID] = {}
        for chat_id, usuario_id_raw in chat_a_usuario.items():
            try:
                usuario_id = (
                    usuario_id_raw
                    if isinstance(usuario_id_raw, UUID)
                    else UUID(usuario_id_raw)
                )
            except (TypeError, ValueError) as error:
                raise ValueError(
                    "El mapeo debe asociar chats con UUID de usuario."
                ) from error
            self._chat_a_usuario[normalizar_chat_id(chat_id)] = usuario_id
        self._usuario_a_chat = {
            usuario_id: chat_id
            for chat_id, usuario_id in self._chat_a_usuario.items()
        }
        self._usuarios = usuarios
        self._conversaciones = conversaciones
        self._router = router
        self._confirmar = confirmar
        self._revertir = revertir
        self._pausar_error = pausar_error
        self._avisar_sano = (lambda: None) if avisar_sano is None else avisar_sano
        self._recordatorios = recordatorios
        self._transporte = _transporte_urllib if transporte is None else transporte
        self._voz = voz
        self._reloj = (lambda: datetime.now(UTC)) if reloj is None else reloj
        self._menu = Menu(usuarios, dia, agenda, habitos, objetivos)
        self._checkins = None if repositorio_dia is None else Checkins(usuarios, repositorio_dia)
        self._metricas = EmisorMetricas() if metricas is None else metricas
        self._por_voz = False
        self._offset: int | None = None
        self._habilitado = bool(
            configuracion.habilitada
            and configuracion.chat_ids & self._chat_a_usuario.keys()
        )
        if configuracion.habilitada and not self._habilitado:
            _LOG.error("Telegram cerrado: no hay asociaciones de chat con usuarios.")

    def obtener_actualizaciones(
        self,
        espera: int,
        timeout_http: float,
    ) -> list[dict[str, object]]:
        """Obtiene actualizaciones mediante long polling ``getUpdates``.

        Raises:
            ValueError: Si los límites de espera no son válidos.
            ErrorTelegram: Si Telegram devuelve una respuesta inválida.
        """
        if not self._habilitado:
            return []
        _validar_esperas(espera, timeout_http)
        parametros: dict[str, object] = {
            "timeout": espera,
            "allowed_updates": ["message", "callback_query"],
        }
        if self._offset is not None:
            parametros["offset"] = self._offset
        respuesta = self._solicitar("getUpdates", parametros, timeout_http)
        resultado = respuesta.get("result")
        if not isinstance(resultado, list):
            raise ErrorTelegram("Telegram devolvió actualizaciones inválidas.")
        actualizaciones: list[dict[str, object]] = []
        for actualizacion in resultado:
            if not isinstance(actualizacion, dict):
                raise ErrorTelegram("Telegram devolvió una actualización inválida.")
            update_id = actualizacion.get("update_id")
            if isinstance(update_id, bool) or not isinstance(update_id, int):
                raise ErrorTelegram("Telegram devolvió una actualización inválida.")
            actualizaciones.append(actualizacion)
        return actualizaciones

    def procesar_actualizacion(
        self,
        actualizacion: Mapping[str, object],
        timeout_http: float,
    ) -> None:
        """Autoriza, registra y enruta una actualización de texto.

        Las entradas de chats no permitidos o sin asociación se ignoran.

        Raises:
            ValueError: Si el timeout HTTP no es válido.
            ErrorTelegram: Si Telegram devuelve errores o datos inválidos.
        """
        if not self._habilitado:
            return
        _validar_timeout_http(timeout_http)
        consulta = actualizacion.get("callback_query")
        if isinstance(consulta, dict):
            self._procesar_boton(consulta, timeout_http)
            return
        mensaje = actualizacion.get("message")
        if not isinstance(mensaje, dict):
            return
        chat = mensaje.get("chat")
        if not isinstance(chat, dict) or chat.get("type") != "private":
            return
        chat_id = _id_desde_actualizacion(chat.get("id"))
        if (
            chat_id is None
            or chat_id not in self._configuracion.chat_ids
            or chat_id not in self._chat_a_usuario
        ):
            return
        texto = mensaje.get("text")
        tiene_texto = isinstance(texto, str) and bool(texto.strip())
        nota = None if tiene_texto else mensaje.get("voice")
        if not tiene_texto and not isinstance(nota, dict):
            return
        usuario_id = self._chat_a_usuario[chat_id]
        usuario = self._usuarios.obtener(usuario_id)
        if not usuario.activo:
            return
        if isinstance(nota, dict):
            texto = self._escuchar(chat_id, nota, timeout_http)
            if texto is None:
                return
        self._por_voz = isinstance(nota, dict)
        try:
            # Primero el check-in: una orden (también /menu) cierra la pregunta abierta y sigue.
            if self._checkins is not None:
                respuesta = self._checkins.texto(usuario, texto.strip(), self._reloj())
                if respuesta is not None:
                    self._enviar_texto(chat_id, respuesta, timeout_http)
                    return
            orden = texto.strip().split()[0].lower().split("@", 1)[0]
            if orden == "/menu":
                mensaje_menu, teclado = self._menu.abrir(usuario, self._reloj())
                self._enviar_texto(chat_id, mensaje_menu, timeout_http, teclado)
                return
            self._atender(chat_id, usuario_id, usuario, texto.strip(), timeout_http)
        finally:
            self._por_voz = False

    def _atender(
        self,
        chat_id: str,
        usuario_id: UUID,
        usuario: object,
        texto: str,
        timeout_http: float,
    ) -> None:
        conversacion = self._obtener_conversacion(usuario_id)
        if usuario.preferencias.get(_PREFERENCIA_ZONA_CONFIRMADA) is True:
            self._procesar_texto(
                chat_id,
                usuario_id,
                conversacion.id,
                texto,
                timeout_http,
            )
            return
        self._confirmar_zona_y_procesar(
            chat_id,
            usuario_id,
            conversacion.id,
            texto,
            timeout_http,
        )

    def enviar_recordatorios_vencidos(self, timeout_http: float) -> int:
        """Envia los recordatorios vencidos y los marca como enviados."""

        if self._recordatorios is None or not self._habilitado:
            return 0

        enviados = 0

        for recordatorio in self._recordatorios.vencidos():
            chat_id = self._usuario_a_chat.get(recordatorio.usuario_id)

            if chat_id is None:
                continue

            try:
                self._enviar_texto(
                    chat_id,
                    f"Recordatorio: {recordatorio.mensaje}",
                    timeout_http,
                )
            except ErrorTelegram as error:
                self._registrar_error("recordatorio", error)
                continue

            self._recordatorios.marcar_enviado(recordatorio.id)
            enviados += 1

        return enviados

    def enviar_nota(self, texto: str, timeout_http: float) -> bool:
        """Envía un aviso de texto al primer chat asociado. No crea tareas."""
        if not self._habilitado or not texto.strip():
            return False
        _validar_timeout_http(timeout_http)
        for chat_id in self._usuario_a_chat.values():
            self._enviar_texto(chat_id, texto, timeout_http)
            return True
        return False

    def ejecutar(
        self,
        espera: int,
        timeout_http: float,
        detener: Parada,
    ) -> None:
        """Procesa actualizaciones aisladas hasta que ``detener`` devuelve ``True``.

        Cada actualización exitosa se confirma antes de avanzar el offset. Ante
        un fallo se revierte, se registra solo el tipo de error y se pausa.

        Raises:
            ValueError: Si los límites de espera no son válidos.
        """
        if not self._habilitado:
            return
        _validar_esperas(espera, timeout_http)
        while self._habilitado and not detener():
            try:
                self.enviar_recordatorios_vencidos(timeout_http)
            except Exception as error:  # noqa: BLE001 - un recordatorio no puede tumbar el bucle
                self._registrar_error("recordatorios", error)
            try:
                self._lanzar_checkins(timeout_http)
            except Exception as error:  # noqa: BLE001 - un check-in no puede tumbar el bucle
                self._registrar_error("checkin", error)
            try:
                self._metricas.escribir_si_toca(self._reloj().timestamp())
            except Exception as error:  # noqa: BLE001 - el emisor no puede tumbar el bucle
                self._registrar_error("metricas", error)
            try:
                actualizaciones = self.obtener_actualizaciones(espera, timeout_http)
            except Exception as error:  # noqa: BLE001 - un corte de red no puede tumbar el bucle
                self._registrar_error("consulta", error)
                self._pausar_error()
                continue
            sano = True
            for actualizacion in actualizaciones:
                try:
                    update_id = _validar_update_id(actualizacion)
                    self.procesar_actualizacion(actualizacion, timeout_http)
                    self._confirmar()
                except Exception as error:  # noqa: BLE001 - un mensaje malo no puede tumbar el bucle
                    try:
                        self._revertir()
                    except Exception as error_reversion:  # noqa: BLE001 - la reversión también se aísla
                        self._registrar_error("reversión", error_reversion)
                        raise ErrorTelegram(
                            "No se pudo revertir la actualización de Telegram."
                        ) from None
                    self._registrar_error("actualización", error)
                    self._pausar_error()
                    sano = False
                    break
                self._offset = max(self._offset or 0, update_id + 1)
            if sano:
                self._avisar_sano()

    def _registrar_error(self, etapa: str, error: Exception) -> None:
        """Registra solo la etapa y el tipo, nunca mensajes potencialmente sensibles."""
        _LOG.error(
            "Error de Telegram durante %s (%s).",
            etapa,
            type(error).__name__,
        )
        if "timeout" in type(error).__name__.lower():
            self._metricas.anotar("ollama_timeout")
            return
        self._metricas.anotar("tool_errors", _ETAPA_METRICA.get(etapa, "herramienta"))

    def _lanzar_checkins(self, timeout_http: float) -> None:
        """Manda la pregunta de mañana o de noche si hoy todavía no se ha hecho."""
        if self._checkins is None:
            return
        ahora = self._reloj()
        for chat_id, usuario_id in self._chat_a_usuario.items():
            usuario = self._usuarios.obtener(usuario_id)
            if not usuario.activo:
                continue
            aviso = self._checkins.aviso_si_toca(usuario, ahora)
            if aviso is None:
                continue
            texto, teclado = aviso
            self._enviar_texto(chat_id, texto, timeout_http, teclado)

    def _procesar_boton(self, consulta: Mapping[str, object], timeout_http: float) -> None:
        """Cierra el reloj de Telegram y abre la pantalla del botón, si es válido."""
        callback_id = consulta.get("id")
        if isinstance(callback_id, str) and callback_id:
            try:
                self._solicitar(
                    "answerCallbackQuery",
                    {"callback_query_id": callback_id},
                    timeout_http,
                )
            except ErrorTelegram:
                return
        mensaje = consulta.get("message")
        if not isinstance(mensaje, dict):
            return
        chat = mensaje.get("chat")
        if not isinstance(chat, dict) or chat.get("type") != "private":
            return
        chat_id = _id_desde_actualizacion(chat.get("id"))
        if (
            chat_id is None
            or chat_id not in self._configuracion.chat_ids
            or chat_id not in self._chat_a_usuario
        ):
            return
        dato = consulta.get("data")
        if not callback_valido(dato):
            return
        usuario_id = self._chat_a_usuario[chat_id]
        usuario = self._usuarios.obtener(usuario_id)
        if not usuario.activo:
            return
        ahora = self._reloj()
        if isinstance(dato, str) and dato.startswith("chk:") and self._checkins is not None:
            texto, teclado = self._checkins.boton(usuario, dato, ahora)
        else:
            resultado = self._menu.pulsar(usuario, str(dato), ahora)
            if resultado is None:
                return
            texto, teclado = resultado
        self._enviar_texto(chat_id, texto, timeout_http, teclado)

    def _confirmar_zona_y_procesar(
        self,
        chat_id: str,
        usuario_id: UUID,
        conversacion_id: UUID,
        texto: str,
        timeout_http: float,
    ) -> None:
        """Solicita una zona válida y después enruta la solicitud guardada."""
        mensajes = self._conversaciones.listar_mensajes(usuario_id, conversacion_id)
        pendiente = next(
            (
                mensaje
                for mensaje in reversed(mensajes)
                if mensaje.metadatos.get(_METADATO_PENDIENTE_ZONA) is True
            ),
            None,
        )
        if pendiente is None:
            self._conversaciones.agregar_mensaje(
                usuario_id,
                conversacion_id,
                RolMensaje.USUARIO,
                texto,
                {_METADATO_PENDIENTE_ZONA: True},
            )
            self._responder(
                chat_id,
                conversacion_id,
                "Antes de activar Telegram, indica tu zona horaria IANA "
                "(por ejemplo, Europe/Madrid).",
                timeout_http,
            )
            return

        self._conversaciones.agregar_mensaje(
            usuario_id,
            conversacion_id,
            RolMensaje.USUARIO,
            texto,
            {_METADATO_CONFIGURACION: "zona_horaria"},
        )
        try:
            ZoneInfo(texto.strip())
        except (ZoneInfoNotFoundError, ValueError):
            self._responder(
                chat_id,
                conversacion_id,
                "No reconocí esa zona horaria. Indica un nombre IANA, "
                "por ejemplo, Europe/Madrid.",
                timeout_http,
            )
            return
        self._usuarios.cambiar_zona_horaria(usuario_id, texto.strip())
        self._indicar_escribiendo(chat_id, timeout_http)
        salida = self._crear_salida(
            usuario_id,
            conversacion_id,
            pendiente.contenido,
        )
        self._usuarios.cambiar_preferencia(
            usuario_id,
            _PREFERENCIA_ZONA_CONFIRMADA,
            True,
        )
        self._enviar_salida(
            chat_id,
            conversacion_id,
            salida,
            timeout_http,
        )

    def _procesar_texto(
        self,
        chat_id: str,
        usuario_id: UUID,
        conversacion_id: UUID,
        texto: str,
        timeout_http: float,
    ) -> None:
        self._conversaciones.agregar_mensaje(
            usuario_id,
            conversacion_id,
            RolMensaje.USUARIO,
            texto,
        )
        self._indicar_escribiendo(chat_id, timeout_http)
        salida = self._crear_salida(usuario_id, conversacion_id, texto)
        self._enviar_salida(chat_id, conversacion_id, salida, timeout_http)

    def _crear_salida(
        self,
        usuario_id: UUID,
        conversacion_id: UUID,
        texto: str,
    ) -> dict[str, object]:
        mensajes = self._conversaciones.listar_mensajes(usuario_id, conversacion_id)
        historial = _mensajes_para_modelo(mensajes)
        resultado = self._router.procesar(
            usuario_id,
            conversacion_id,
            texto,
            historial,
        )
        return resultado or {
            "ok": False,
            "error": "No he podido interpretar la solicitud.",
        }

    def _enviar_salida(
        self,
        chat_id: str,
        conversacion_id: UUID,
        salida: dict[str, object],
        timeout_http: float,
    ) -> None:
        texto = formatear_respuesta(salida)
        self._conversaciones.agregar_mensaje(
            self._chat_a_usuario[chat_id],
            conversacion_id,
            RolMensaje.ASISTENTE,
            texto,
            {"resultado": salida},
        )
        self._enviar_texto(chat_id, texto, timeout_http)
        if self._por_voz:
            self._hablar(chat_id, texto, timeout_http)

    def _responder(
        self,
        chat_id: str,
        conversacion_id: UUID,
        texto: str,
        timeout_http: float,
    ) -> None:
        self._conversaciones.agregar_mensaje(
            self._chat_a_usuario[chat_id],
            conversacion_id,
            RolMensaje.ASISTENTE,
            texto,
            {_METADATO_CONFIGURACION: "zona_horaria"},
        )
        self._enviar_texto(chat_id, texto, timeout_http)
        if self._por_voz:
            self._hablar(chat_id, texto, timeout_http)

    def _escuchar(self, chat_id: str, nota: Mapping[str, object], timeout_http: float) -> str | None:
        """Texto de una nota de voz del chat permitido; si no se puede, se lo dice y devuelve ``None``.

        El audio solo se descarga de chats permitidos y no se guarda ni se registra.
        """
        if self._voz is None:
            self._enviar_texto(chat_id, SIN_VOZ, timeout_http)
            return None
        segundos, tamano, file_id = nota.get("duration"), nota.get("file_size"), nota.get("file_id")
        if (isinstance(segundos, int) and segundos > MAX_SEGUNDOS) or (
            isinstance(tamano, int) and tamano > MAX_AUDIO
        ):
            self._enviar_texto(chat_id, NO_TE_ENTIENDO.format(motivo="es demasiado larga"), timeout_http)
            return None
        try:
            if not isinstance(file_id, str) or not file_id:
                raise ErrorVoz("La nota de voz no trae identificador.")
            texto = self._voz.a_texto(self._descargar(file_id, timeout_http))
        except (ErrorVoz, ErrorTelegram) as error:
            _LOG.warning("Nota de voz sin transcribir (%s).", type(error).__name__)
            self._enviar_texto(
                chat_id, NO_TE_ENTIENDO.format(motivo="el servicio de voz no responde"), timeout_http
            )
            return None
        if not texto:
            self._enviar_texto(chat_id, NO_TE_ENTIENDO.format(motivo="no se oye nada"), timeout_http)
            return None
        self._enviar_texto(chat_id, f"🎙️ He entendido: «{texto[:500]}»", timeout_http)
        return texto

    def _descargar(self, file_id: str, timeout_http: float) -> bytes:
        resultado = self._solicitar("getFile", {"file_id": file_id}, timeout_http).get("result")
        ruta = resultado.get("file_path") if isinstance(resultado, dict) else None
        if not isinstance(ruta, str) or not ruta or ".." in ruta:
            raise ErrorTelegram("Telegram no devolvió la ruta del audio.")
        solicitud = Request(
            f"https://api.telegram.org/file/bot{self._configuracion.token}/{quote(ruta)}", method="GET"
        )
        try:
            audio = self._transporte(solicitud, timeout_http)
        except OSError:
            raise ErrorTelegram("No se pudo descargar la nota de voz.") from None
        if len(audio) > MAX_AUDIO:
            raise ErrorVoz("La nota de voz es demasiado grande.")
        return audio

    def _hablar(self, chat_id: str, texto: str, timeout_http: float) -> None:
        """Además del texto, la respuesta como nota de voz; si falla, basta con el texto."""
        if self._voz is None:
            return
        try:
            cuerpo, tipo = _multipart({"chat_id": chat_id}, ("voice", self._voz.a_voz(texto), "audio/ogg"))
            solicitud = Request(
                f"https://api.telegram.org/bot{self._configuracion.token}/sendVoice",
                data=cuerpo,
                headers={"Content-Type": tipo},
                method="POST",
            )
            respuesta = json.loads(self._transporte(solicitud, timeout_http).decode("utf-8"))
            if not isinstance(respuesta, dict) or respuesta.get("ok") is not True:
                raise ErrorTelegram("Telegram rechazó la nota de voz.")
        except (ErrorVoz, ErrorTelegram, OSError, ValueError) as error:
            _LOG.warning("Respuesta sin nota de voz (%s).", type(error).__name__)

    def _indicar_escribiendo(self, chat_id: str, timeout_http: float) -> None:
        """Avisa de que el bot escribe. Si Telegram lo rechaza, el turno sigue."""
        try:
            self._solicitar(
                "sendChatAction",
                {"chat_id": int(chat_id), "action": "typing"},
                timeout_http,
            )
        except (ErrorTelegram, OSError, ValueError):
            return

    def _enviar_texto(
        self,
        chat_id: str,
        texto: str,
        timeout_http: float,
        reply_markup: dict | None = None,
    ) -> None:
        trozos = list(_trocear(texto, _MAX_CARACTERES))
        for indice, fragmento in enumerate(trozos):
            parametros: dict[str, object] = {"chat_id": int(chat_id), "text": fragmento}
            if reply_markup is not None and indice == 0:
                parametros["reply_markup"] = reply_markup
            self._solicitar("sendMessage", parametros, timeout_http)

    def _obtener_conversacion(self, usuario_id: UUID) -> Conversacion:
        conversaciones = self._conversaciones.listar_conversaciones(
            usuario_id,
            solo_activas=True,
        )
        if conversaciones:
            return conversaciones[0]
        return self._conversaciones.iniciar_conversacion(usuario_id, "Telegram")

    def _solicitar(
        self,
        metodo: str,
        parametros: Mapping[str, object],
        timeout: float,
    ) -> dict[str, object]:
        _validar_timeout_http(timeout)
        solicitud = Request(
            f"https://api.telegram.org/bot{self._configuracion.token}/{metodo}",
            data=json.dumps(parametros, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            contenido = self._transporte(solicitud, timeout)
        except ErrorHTTPTelegram as error:
            # Solo el código (409 = otro programa con el mismo token, 401 = token malo…): nunca la URL.
            _LOG.error("Falló la comunicación con Telegram en %s (HTTP %s).", metodo, error.codigo)
            raise ErrorTelegram("No se pudo completar la solicitud a Telegram.") from None
        except OSError:
            _LOG.error("Falló la comunicación con Telegram en %s.", metodo)
            raise ErrorTelegram("No se pudo completar la solicitud a Telegram.") from None
        try:
            respuesta = json.loads(contenido.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ErrorTelegram("Telegram devolvió una respuesta inválida.") from None
        if not isinstance(respuesta, dict) or respuesta.get("ok") is not True:
            raise ErrorTelegram(f"Telegram rechazó la operación {metodo}.")
        return respuesta


def _id_desde_actualizacion(valor: object) -> str | None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor == 0:
        return None
    return str(valor)


def _formatear_resumen(datos: Mapping[str, object]) -> str:
    """Convierte el resumen del día en una respuesta natural."""

    dias = {
        0: "lunes",
        1: "martes",
        2: "miércoles",
        3: "jueves",
        4: "viernes",
        5: "sábado",
        6: "domingo",
    }
    meses = {
        1: "enero",
        2: "febrero",
        3: "marzo",
        4: "abril",
        5: "mayo",
        6: "junio",
        7: "julio",
        8: "agosto",
        9: "septiembre",
        10: "octubre",
        11: "noviembre",
        12: "diciembre",
    }

    try:
        fecha = date.fromisoformat(str(datos.get("dia", "")))
        fecha_texto = (
            f"{dias[fecha.weekday()]} {fecha.day} de "
            f"{meses[fecha.month]} de {fecha.year}"
        )
    except (TypeError, ValueError):
        fecha_texto = str(datos.get("dia", "hoy"))

    eventos = datos.get("eventos") or []
    habitos = datos.get("habitos_pendientes") or []
    recordatorios = datos.get("recordatorios") or []

    if not eventos and not habitos and not recordatorios:
        return _embellecer(
            f"Hoy, {fecha_texto}, no tienes eventos ni recordatorios."
        )

    partes = [f"Hoy, {fecha_texto}:"]

    if eventos:
        detalles = []
        for evento in eventos:
            if not isinstance(evento, Mapping):
                continue
            titulo = evento.get("titulo", "Evento")
            inicio = evento.get("inicio", "")
            fin = evento.get("fin", "")
            detalles.append(f"• {titulo} — {inicio} a {fin}")
        partes.append("Eventos:")
        partes.extend(detalles)

    if recordatorios:
        partes.append("Recordatorios:")
        partes.extend(f"• {mensaje}" for mensaje in recordatorios)

    if habitos:
        partes.append("Hábitos pendientes:")
        partes.extend(f"• {nombre}" for nombre in habitos)

    return _embellecer("\n".join(partes))




def _embellecer(texto: str) -> str:
    """Mejora la presentacion: mayusculas, vinetas y puntuacion."""

    lineas = []

    for linea in texto.split("\n"):
        linea = re.sub(
            r"^(\s*[\u2022\-]\s*)([a-z\u00e1-\u00ff])",
            lambda coincidencia: (
                coincidencia.group(1)
                + coincidencia.group(2).upper()
            ),
            linea,
        )

        if linea and linea[0].isalpha():
            linea = linea[0].upper() + linea[1:]

        lineas.append(linea)

    texto = "\n".join(lineas)

    texto = re.sub(
        r"(?<=[.!?]\s)([a-z\u00e1-\u00ff])",
        lambda coincidencia: coincidencia.group(1).upper(),
        texto,
    )

    return texto

def formatear_respuesta(salida: Mapping[str, object]) -> str:
    """Convierte una salida interna a texto natural, sin claves ni UUID.

    Las respuestas no exitosas incluyen los nombres de candidatos, nunca sus
    UUID. Los identificadores que aparezcan en textos se redactan.
    """
    if salida.get("ok") is True:
        datos = _valor_legible(salida.get("datos"))
        if isinstance(datos, Mapping) and {
            "dia",
            "eventos",
            "habitos_pendientes",
            "recordatorios",
        } <= set(datos):
            return _redactar_uuid(_formatear_resumen(datos))
        texto = _limpiar_texto(_formatear_valor(datos))
        return _embellecer(texto or "Solicitud completada.")
    error = salida.get("error")
    texto = _limpiar_texto(error) if isinstance(error, str) else (
        "No he podido interpretar la solicitud."
    )
    candidatos = salida.get("candidatos")
    nombres = [
        _limpiar_texto(candidato["nombre"])
        for candidato in candidatos
        if isinstance(candidato, Mapping)
        and isinstance(candidato.get("nombre"), str)
        and candidato["nombre"].strip()
    ] if isinstance(candidatos, list) else []
    if nombres:
        texto = f"{texto} Opciones: {', '.join(nombres)}."
    return texto


def _formatear_valor(valor: object) -> str:
    """Aplana datos en frases. Las claves de envoltura no se muestran."""
    if isinstance(valor, str):
        legible = _valor_legible(valor)
        if legible is not valor:
            return _formatear_valor(legible)
        return _redactar_uuid(valor.strip())
    if isinstance(valor, Mapping):
        envoltorio = []
        resto = []
        for clave, dato in valor.items():
            if not isinstance(clave, str):
                continue
            normalizada = clave.casefold()
            if normalizada == "id" or normalizada.endswith("_id"):
                continue
            contenido = _formatear_valor(dato)
            if not contenido:
                continue
            if normalizada in _CLAVES_ENVOLTORIO:
                envoltorio.append(contenido)
            else:
                etiqueta = clave.replace("_", " ").capitalize()
                resto.append(f"{etiqueta}: {contenido}")
        return "\n".join(envoltorio + resto)
    if isinstance(valor, list):
        return "; ".join(
            contenido
            for elemento in valor
            if (contenido := _formatear_valor(elemento))
        )
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    if isinstance(valor, (int, float)):
        return str(valor)
    return ""


def _valor_legible(valor: object) -> object:
    """Si el modelo devolvió JSON dentro de un texto, lo abre una vez."""
    if not isinstance(valor, str):
        return valor
    texto = valor.strip()
    if not (
        (texto.startswith("{") and texto.endswith("}"))
        or (texto.startswith("[") and texto.endswith("]"))
    ):
        return valor
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        return valor


def _limpiar_texto(texto: str) -> str:
    """Quita prefijos técnicos y UUID del texto que verá la persona."""
    limpio = _PREFIJO_TECNICO.sub("", _redactar_uuid(texto))
    return limpio.strip()


def _mensajes_para_modelo(mensajes: list) -> list[dict[str, object]]:
    """Historial limpio. La confirmación viaja en un mensaje interno."""
    historial: list[dict[str, object]] = []
    for mensaje in mensajes:
        if mensaje.esta_vacio():
            continue
        if _METADATO_CONFIGURACION in mensaje.metadatos:
            continue
        historial.append(
            {"role": ROLES_MODELO[mensaje.rol], "content": mensaje.contenido}
        )
        resultado = mensaje.metadatos.get("resultado")
        if (
            mensaje.rol == RolMensaje.ASISTENTE
            and isinstance(resultado, Mapping)
            and isinstance(resultado.get("confirmacion_pendiente"), Mapping)
        ):
            historial.append(
                {
                    "role": "assistant",
                    "content": json.dumps(resultado, ensure_ascii=False),
                    "interno": True,
                }
            )
    return historial[-20:]


def _trocear(texto: str, limite: int) -> list[str]:
    """Parte por párrafo, línea o palabra antes de cortar a la fuerza."""
    if limite < 1:
        raise ValueError("El tamaño de fragmento debe ser positivo.")
    partes: list[str] = []
    resto = texto
    while resto:
        if len(resto) <= limite:
            partes.append(resto)
            break
        ventana = resto[:limite]
        minimo = limite // 2
        corte = limite
        for separador in ("\n\n", "\n", " "):
            posicion = ventana.rfind(separador)
            if posicion >= minimo:
                corte = posicion + len(separador)
                break
        partes.append(resto[:corte])
        resto = resto[corte:]
    return partes


def _redactar_uuid(texto: str) -> str:
    """Sustituye UUID por una etiqueta no identificadora."""
    return _UUID_TEXTO.sub("[identificador]", texto)


def _validar_update_id(actualizacion: Mapping[str, object]) -> int:
    """Obtiene el ID de una actualización antes de procesarla."""
    update_id = actualizacion.get("update_id")
    if isinstance(update_id, bool) or not isinstance(update_id, int):
        raise ErrorTelegram("Telegram devolvió una actualización inválida.")
    return update_id


def _validar_esperas(espera: int, timeout_http: float) -> None:
    if isinstance(espera, bool) or not isinstance(espera, int) or not 1 <= espera <= 50:
        raise ValueError("La espera de long polling debe estar entre 1 y 50 segundos.")
    _validar_timeout_http(timeout_http)
    if timeout_http <= espera:
        raise ValueError("El timeout HTTP debe ser mayor que la espera.")


def _validar_timeout_http(timeout: float) -> None:
    try:
        valido = (
            not isinstance(timeout, bool)
            and isinstance(timeout, (int, float))
            and math.isfinite(timeout)
            and timeout > 0
        )
    except (OverflowError, TypeError, ValueError):
        valido = False
    if not valido:
        raise ValueError("El timeout HTTP debe ser positivo y finito.")


def _transporte_urllib(solicitud: Request, timeout: float) -> bytes:
    """Envía una solicitud con urllib sin exponer errores con URL completa."""
    try:
        with urlopen(solicitud, timeout=timeout) as respuesta:
            return respuesta.read()
    except HTTPError as error:
        codigo = error.code
        error.close()
        raise ErrorHTTPTelegram(codigo) from None
    except OSError:
        raise OSError("Falló el transporte HTTP de Telegram.") from None


def _multipart(campos: Mapping[str, object], fichero: tuple[str, bytes, str]) -> tuple[bytes, str]:
    """Cuerpo ``multipart/form-data`` (para ``sendVoice``) sin dependencias."""
    frontera = "----heimdall" + os.urandom(12).hex()
    partes = [
        f'--{frontera}\r\nContent-Disposition: form-data; name="{clave}"\r\n\r\n{valor}\r\n'.encode()
        for clave, valor in campos.items()
    ]
    nombre, datos, tipo = fichero
    partes.append(
        f'--{frontera}\r\nContent-Disposition: form-data; name="{nombre}"; filename="{nombre}.ogg"\r\n'
        f"Content-Type: {tipo}\r\n\r\n".encode()
        + datos
        + b"\r\n"
    )
    partes.append(f"--{frontera}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={frontera}"
