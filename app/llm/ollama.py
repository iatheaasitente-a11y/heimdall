"""Cliente mínimo de Ollama con salida estructurada y sin reintentos."""

import ipaddress
import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from app.llm.interfaz import ErrorRespuestaLLM, MotorLLM, RespuestaEstructurada

# Algo más alta que en la clasificación (0): suena natural sin volverse imprevisible.
TEMPERATURA_CONVERSACION = 0.6

_CERCA = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _objeto_json(contenido: object) -> object:
    """Lee el JSON del modelo aunque venga envuelto en texto o en una cerca."""
    if not isinstance(contenido, str):
        raise ErrorRespuestaLLM("Ollama devolvió una respuesta inválida.")
    texto = _CERCA.sub("", contenido.strip())
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        objeto = _primer_objeto(texto)
        if objeto is None:
            raise ErrorRespuestaLLM("Ollama devolvió una respuesta inválida.") from None
        try:
            return json.loads(objeto)
        except json.JSONDecodeError as error:
            raise ErrorRespuestaLLM("Ollama devolvió una respuesta inválida.") from error


def _primer_objeto(texto: str) -> str | None:
    """Recorta el primer objeto JSON, respetando cadenas y escapes."""
    inicio = texto.find("{")
    if inicio < 0:
        return None
    profundidad = 0
    en_cadena = False
    escape = False
    for indice in range(inicio, len(texto)):
        caracter = texto[indice]
        if en_cadena:
            if escape:
                escape = False
            elif caracter == "\\":
                escape = True
            elif caracter == '"':
                en_cadena = False
            continue
        if caracter == '"':
            en_cadena = True
        elif caracter == "{":
            profundidad += 1
        elif caracter == "}":
            profundidad -= 1
            if profundidad == 0:
                return texto[inicio : indice + 1]
    return None


class MotorOllama(MotorLLM):
    """Interpreta mensajes usando Ollama en esta máquina o en la red de casa."""

    def __init__(
        self,
        url: str | None = None,
        modelo: str | None = None,
        timeout: float | None = None,
    ) -> None:
        """Configura endpoint, modelo explícito y tiempo máximo por solicitud.

        Sin ``url`` se usa ``HEIMDALL_OLLAMA_URL`` o, si no existe,
        ``http://127.0.0.1:11434``. Se admite la dirección base
        (``http://<ip-privada>:11434``) o el endpoint completo (``.../api/chat``).

        Raises:
            ValueError: Si falta el modelo, la URL no es local o privada, o un
                timeout no es positivo y finito.
        """
        if url is None:
            url = os.getenv("HEIMDALL_OLLAMA_URL", "").strip() or URL_OLLAMA_POR_DEFECTO
        url = _normalizar_url(url)
        if not isinstance(modelo, str) or not modelo.strip():
            raise ValueError("Se debe indicar explícitamente el nombre del modelo.")
        if timeout is None:
            try:
                timeout = float(os.getenv("HEIMDALL_LLM_TIMEOUT", "10"))
            except ValueError as error:
                raise ValueError(
                    "HEIMDALL_LLM_TIMEOUT debe ser un número positivo y finito."
                ) from error
        _validar_timeout(timeout)
        try:
            partes = urlsplit(url)
            host = partes.hostname
            _ = partes.port
            es_local = host is not None and _host_permitido(host)
        except ValueError as error:
            raise ValueError(
                "La URL de Ollama debe usar un host local válido o una IP privada."
            ) from error
        if (
            partes.scheme not in {"http", "https"}
            or not es_local
            or partes.username is not None
            or partes.password is not None
        ):
            raise ValueError(
                "La URL de Ollama debe usar HTTP(S) y un host local o una IP "
                "privada (red de casa o Tailscale)."
            )
        if not partes.path.endswith("/api/chat"):
            raise ValueError("La URL de Ollama debe terminar en /api/chat.")
        self._url = url
        self._modelo = modelo.strip()
        self._timeout = timeout

    @property
    def modelo(self) -> str:
        """Nombre del modelo configurado."""
        return self._modelo

    def disponible(self, timeout: float = 2.0) -> bool:
        """Indica si Ollama responde en ``/api/version``, sin lanzar errores de red.

        Raises:
            ValueError: Si el timeout no es positivo y finito.
        """
        _validar_timeout(timeout)
        solicitud = Request(self._endpoint("version"), method="GET")
        try:
            with urlopen(solicitud, timeout=timeout) as response:
                response.read()
        except OSError:
            return False
        return True

    def calentar(self, timeout: float | None = None) -> None:
        """Carga el modelo con una solicitud mínima antes de iniciar el chat.

        Raises:
            OSError: Si Ollama no está disponible o falla la solicitud.
            ValueError: Si el timeout indicado no es positivo y finito.
        """
        limite = max(self._timeout, 30.0) if timeout is None else timeout
        _validar_timeout(limite)
        solicitud = Request(
            self._url,
            data=json.dumps(
                {
                    "model": self._modelo,
                    "messages": [{"role": "user", "content": ""}],
                    "stream": False,
                    "options": {"temperature": 0},
                    "keep_alive": "30m",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(solicitud, timeout=limite):
            pass

    def descargar(self, timeout: float, modelo: str | None = None) -> None:
        """Solicita descargar un modelo sin reintentos.

        Raises:
            OSError: Si Ollama no está disponible o falla la solicitud.
            ValueError: Si el timeout o el nombre del modelo no son válidos.
        """
        _validar_timeout(timeout)
        nombre = self._modelo if modelo is None else modelo
        if not isinstance(nombre, str) or not nombre.strip():
            raise ValueError("Se debe indicar explícitamente el nombre del modelo.")
        solicitud = Request(
            self._endpoint("generate"),
            data=json.dumps(
                {"model": nombre.strip(), "keep_alive": 0, "stream": False}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(solicitud, timeout=timeout) as response:
            response.read()

    def modelos_cargados(self, timeout: float) -> tuple[str, ...]:
        """Devuelve los nombres que Ollama informa como cargados.

        Raises:
            OSError: Si Ollama no está disponible o falla la solicitud.
            ErrorRespuestaLLM: Si la respuesta de ``/api/ps`` no es válida.
            ValueError: Si el timeout no es positivo y finito.
        """
        _validar_timeout(timeout)
        solicitud = Request(self._endpoint("ps"), method="GET")
        try:
            with urlopen(solicitud, timeout=timeout) as response:
                datos = json.loads(response.read().decode("utf-8"))
            modelos = datos["models"]
            if not isinstance(modelos, list):
                raise TypeError("models no es una lista")
            nombres = tuple(modelo["name"] for modelo in modelos)
            if any(not isinstance(nombre, str) or not nombre for nombre in nombres):
                raise TypeError("nombre de modelo inválido")
            return nombres
        except ErrorRespuestaLLM:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise ErrorRespuestaLLM(
                "Ollama devolvió una lista de modelos cargados inválida."
            ) from error

    def interpretar(
        self,
        historial: Sequence[Mapping[str, str]],
        herramientas: Sequence[Mapping[str, object]],
    ) -> RespuestaEstructurada:
        """Envía una solicitud estructurada a Ollama, sin reintentar.

        Raises:
            OSError: Si Ollama no está disponible o falla la solicitud.
            ErrorRespuestaLLM: Si el motor no devuelve el formato solicitado.
        """
        instrucciones = (
            "Clasifica la intención del usuario y devuelve solo JSON con "
            "intencion, campos y confianza. No redactes una respuesta final ni "
            "inventes cifras o fechas. Las herramientas disponibles y sus "
            "esquemas son: "
            + json.dumps(list(herramientas), ensure_ascii=False)
        )
        mensajes = [{"role": "system", "content": instrucciones}]
        mensajes.extend(
            {"role": mensaje["role"], "content": mensaje["content"]}
            for mensaje in historial
        )
        solicitud = {
            "model": self._modelo,
            "messages": mensajes,
            "stream": False,
            "format": _ESQUEMA_RESPUESTA,
            "think": False,
            "options": {"temperature": 0},
            "keep_alive": "30m",
        }
        request = Request(
            self._url,
            data=json.dumps(solicitud, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                cuerpo = json.loads(response.read().decode("utf-8"))
            contenido = cuerpo["message"]["content"]
            datos = _objeto_json(contenido)
            if not isinstance(datos, dict) or set(datos) != {
                "intencion",
                "campos",
                "confianza",
            }:
                raise ErrorRespuestaLLM("La respuesta no cumple el esquema esperado.")
            return RespuestaEstructurada(**datos)
        except ErrorRespuestaLLM:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise ErrorRespuestaLLM("Ollama devolvió una respuesta inválida.") from error

    def conversar(
        self,
        historial: Sequence[Mapping[str, str]],
        herramientas: Sequence[Mapping[str, object]],
    ):
        """Pide al modelo que charle o que llame a una herramienta.

        Las herramientas van en ``tools`` (nativo de Ollama), no en el prompt.
        ``think: false`` evita que qwen3 gaste el turno pensando y devuelva un
        contenido vacío (eso acababa en ``MENSAJE_DEGRADADO``).

        Raises:
            OSError: Si Ollama no responde.
            ErrorRespuestaLLM: Si la respuesta no es una decisión válida.
        """
        from app.llm.conversacion import (
            decision_de_mensaje,
            herramientas_nativas,
            instrucciones_sistema,
        )

        mensajes = [{"role": "system", "content": instrucciones_sistema()}]
        mensajes.extend(
            {"role": mensaje["role"], "content": mensaje["content"]}
            for mensaje in historial
        )
        solicitud = {
            "model": self._modelo,
            "messages": mensajes,
            "tools": herramientas_nativas(herramientas),
            "stream": False,
            "think": False,
            "options": {"temperature": TEMPERATURA_CONVERSACION},
            "keep_alive": "30m",
        }
        request = Request(
            self._url,
            data=json.dumps(solicitud, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                cuerpo = json.loads(response.read().decode("utf-8"))
            return decision_de_mensaje(cuerpo["message"])
        except ErrorRespuestaLLM:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise ErrorRespuestaLLM("Ollama devolvió una decisión inválida.") from error

    def _endpoint(self, recurso: str) -> str:
        """Construye otro endpoint de la misma instancia de Ollama."""
        partes = urlsplit(self._url)
        base = partes.path.removesuffix("/api/chat")
        return urlunsplit(
            (partes.scheme, partes.netloc, f"{base}/api/{recurso}", partes.query, "")
        )


URL_OLLAMA_POR_DEFECTO = "http://127.0.0.1:11434"

_NOMBRES_LOCALES = {"localhost", "host.docker.internal"}

# Espacio de direcciones compartido (RFC 6598) que usa Tailscale: 100.64.0.0/10.
_RED_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def _normalizar_url(url: str) -> str:
    """Completa una dirección base de Ollama con ``/api/chat``."""
    url = url.strip()
    partes = urlsplit(url)
    if partes.path.rstrip("/"):
        return url  # ruta explícita: se valida tal cual
    return urlunsplit((partes.scheme, partes.netloc, "/api/chat", partes.query, ""))


def _host_permitido(host: str) -> bool:
    """Acepta ``localhost``, ``host.docker.internal`` e IPs de loopback, red privada o Tailscale.

    Los demás nombres DNS se rechazan: podrían resolver a una máquina de
    Internet y los mensajes del usuario saldrían de casa.
    ``host.docker.internal`` es el nombre que Docker da a la propia máquina
    anfitriona (donde corre Ollama cuando Heimdall va en un contenedor).

    Raises:
        ValueError: Si el host no es uno de esos nombres ni una IP.
    """
    if host.lower().rstrip(".") in _NOMBRES_LOCALES:
        return True
    ip = ipaddress.ip_address(host)
    if ip.is_loopback:
        return True
    if ip.version == 4 and ip in _RED_TAILSCALE:
        return True
    return ip.is_private and not (ip.is_unspecified or ip.is_link_local or ip.is_multicast)


_ESQUEMA_RESPUESTA = {
    "type": "object",
    "properties": {
        "intencion": {"type": "string"},
        "campos": {"type": "object"},
        "confianza": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["intencion", "campos", "confianza"],
    "additionalProperties": False,
}


def _validar_timeout(timeout: float) -> None:
    """Rechaza límites de red inválidos."""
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
        raise ValueError("El timeout debe ser un número positivo y finito.")
