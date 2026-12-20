"""Notas de voz con el servicio de voz LOCAL de la oficina (aithea: infra/docker/voz, P95).

El servicio (faster-whisper + Piper) vive en la red interna de Docker de win1: el audio no sale de la máquina,
no se guarda y no se registra. La dirección va en ``HEIMDALL_VOZ_URL`` (por ejemplo ``http://voz:8770``). Si
no está, o no es una dirección local, Heimdall sigue solo con texto.

- ``a_texto(audio)``: ``POST /stt`` → el texto de la nota.
- ``a_voz(texto)``: ``POST /tts?formato=ogg`` → OGG/Opus, lo que Telegram enseña como nota de voz.

Sin proxy, sin redirecciones y con tiempos y tamaños máximos.
"""

import ipaddress
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from urllib.request import Request

ENTORNO = "HEIMDALL_VOZ_URL"
MAX_AUDIO = 10 * 1024 * 1024
MAX_SEGUNDOS = 300
MAX_HABLAR = 600
TIEMPO_STT = 180.0
TIEMPO_TTS = 90.0
_TAILSCALE = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fd7a:115c:a1e0::/48"),
)
Abrir = Callable[[Request, float], bytes]


class ErrorVoz(RuntimeError):
    """El servicio de voz no contesta o no puede; nunca lleva audio ni texto."""


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        fp.close()
        raise urllib.error.HTTPError(req.full_url, code, "redirección no permitida", headers, None)


def es_local(url: str) -> bool:
    """¿La URL apunta a esta máquina, a la red de casa, a Tailscale o a un servicio de Docker?"""
    try:
        partes = urllib.parse.urlsplit(url or "")
        host = (partes.hostname or "").lower()
    except ValueError:
        return False
    if partes.scheme not in ("http", "https") or not host or partes.username or partes.password:
        return False
    if host == "localhost" or host.endswith(".ts.net"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Un nombre sin puntos (p. ej. «voz») solo existe en la red de Docker: nunca es de internet.
        return partes.scheme == "http" and "." not in host and host.replace("-", "").isalnum()
    return ip.is_loopback or ip.is_private or any(ip in red for red in _TAILSCALE)


def _abrir_urllib(solicitud: Request, timeout: float) -> bytes:
    abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SinRedirecciones())
    try:
        with abridor.open(solicitud, timeout=timeout) as respuesta:
            return respuesta.read(MAX_AUDIO + 1)
    except urllib.error.HTTPError as error:
        with error:
            raise ErrorVoz(f"El servicio de voz contestó {error.code}.") from None
    except OSError as error:
        raise ErrorVoz(f"El servicio de voz no contesta ({type(error).__name__}).") from None


class ClienteVoz:
    """Cliente del servicio de voz local."""

    def __init__(self, url: str, abrir: Abrir | None = None) -> None:
        self.url = url.rstrip("/")
        self._abrir = _abrir_urllib if abrir is None else abrir

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str] | None = None) -> "ClienteVoz | None":
        """El cliente de ``HEIMDALL_VOZ_URL``, o ``None`` si no está o no es local."""
        url = ((os.environ if entorno is None else entorno).get(ENTORNO) or "").strip()
        return cls(url) if url and es_local(url) else None

    def _pedir(self, ruta: str, cuerpo: bytes, tipo: str, tiempo: float) -> bytes:
        solicitud = Request(self.url + ruta, data=cuerpo, method="POST", headers={"Content-Type": tipo})
        try:
            return self._abrir(solicitud, tiempo)
        except ErrorVoz:
            raise
        except OSError as error:
            raise ErrorVoz(f"El servicio de voz no contesta ({type(error).__name__}).") from None

    def a_texto(self, audio: bytes, idioma: str = "es") -> str:
        """Texto de una nota de voz.

        Raises:
            ErrorVoz: Si el audio no vale o el servicio no puede.
        """
        if not audio or len(audio) > MAX_AUDIO:
            raise ErrorVoz("La nota de voz está vacía o es demasiado grande.")
        datos = self._pedir(f"/stt?idioma={idioma}", audio, "application/octet-stream", TIEMPO_STT)
        try:
            texto = json.loads(datos.decode("utf-8")).get("texto")
        except (UnicodeDecodeError, ValueError, AttributeError):
            texto = None
        if not isinstance(texto, str):
            raise ErrorVoz("El servicio de voz devolvió una respuesta inválida.")
        return texto.strip()

    def a_voz(self, texto: str) -> bytes:
        """Nota de voz OGG/Opus con, como mucho, los primeros ``MAX_HABLAR`` caracteres.

        Raises:
            ErrorVoz: Si no hay texto o el servicio no puede.
        """
        texto = (texto or "").strip()[:MAX_HABLAR]
        if not texto:
            raise ErrorVoz("No hay texto que leer.")
        ogg = self._pedir(
            "/tts?formato=ogg",
            json.dumps({"texto": texto}, ensure_ascii=False).encode("utf-8"),
            "application/json",
            TIEMPO_TTS,
        )
        if not ogg.startswith(b"OggS"):
            raise ErrorVoz("El servicio de voz no devolvió OGG.")
        return ogg
