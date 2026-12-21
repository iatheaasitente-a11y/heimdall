"""Lectura web de solo lectura. Bloquea redes privadas y sigue pocos saltos.

Contra el DNS rebinding (P104): el nombre se resuelve una sola vez, se comprueban todas sus IP y la
conexión se abre contra esas IP ya comprobadas. El nombre solo se usa para el SNI, la cabecera Host y la
verificación del certificado. Sin proxies del entorno.
"""

import http.client
import ipaddress
import os
import re
import socket
import ssl
from collections.abc import Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

_TAILSCALE = ipaddress.ip_network((0x64400000, 10))
_NOMBRES_LOCALES = {"localhost", "host.docker.internal"}
_BUSQUEDA_PUBLICA = (
    "https://api.duckduckgo.com/?format=json&no_html=1&skip_disambig=1"
)
_SCRIPT = re.compile(r"(?is)<script\b[^>]*>.*?</script>")
_ESTILO = re.compile(r"(?is)<style\b[^>]*>.*?</style>")
_ETIQUETA = re.compile(r"(?s)<[^>]+>")
_HUECOS = re.compile(r"[ \t]{2,}")
_LINEAS = re.compile(r"\n{3,}")
MAX_SALTOS = 2
_TOPE_BYTES = 65536
_TOPE_TIMEOUT = 30.0
_MARCAS = {"1", "true", "si", "sí", "on"}


class ErrorWeb(ValueError):
    """La dirección no se puede leer con esta política."""


Resolver = Callable[[str, int], list[tuple]]


class _SinSeguir(HTTPRedirectHandler):
    """No sigue redirecciones: el llamador comprueba el destino."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Rechaza el salto automático."""
        return


class _ConexionFijada(http.client.HTTPSConnection):
    """HTTPS contra IP ya comprobadas: no vuelve a preguntar al DNS."""

    def __init__(self, host, *args, ips: tuple[str, ...] = (), **kwargs) -> None:
        super().__init__(host, *args, **kwargs)
        self._ips = tuple(ips)

    def connect(self) -> None:
        """Prueba las IP comprobadas en orden. El certificado se verifica con el nombre."""
        if not self._ips:
            raise OSError("sin direcciones comprobadas")
        ultimo: OSError | None = None
        for ip in self._ips:
            try:
                crudo = socket.create_connection((ip, self.port), self.timeout)
            except OSError as error:
                ultimo = error
                continue
            self.sock = self._context.wrap_socket(crudo, server_hostname=self.host)
            return
        raise ultimo or OSError("no se pudo conectar")


class _HTTPSFijado(HTTPSHandler):
    """Abre cada petición HTTPS con ``_ConexionFijada``."""

    def __init__(self, ips: tuple[str, ...]) -> None:
        super().__init__(context=ssl.create_default_context())
        self.ips = tuple(ips)

    def https_open(self, req):
        """Como el de urllib, pero sin resolver otra vez el nombre."""
        def fabrica(host, **kwargs):
            return _ConexionFijada(host, ips=self.ips, **kwargs)

        return self.do_open(fabrica, req, context=self._context)


class _SinHTTP(HTTPHandler):
    """``http://`` nunca conecta (``_comprobar`` ya lo rechaza; esto es la segunda puerta)."""

    def http_open(self, req):
        """Rechaza sin abrir ningún socket."""
        raise URLError("solo https")


def _abridor_fijado(ips: tuple[str, ...]):
    """Abridor sin proxies, sin http, sin redirecciones automáticas y con la conexión fijada a ``ips``."""
    return build_opener(ProxyHandler({}), _SinSeguir, _SinHTTP, _HTTPSFijado(ips))


class ClienteWeb:
    """GET con tope de tiempo y de bytes. Sin cookies ni credenciales."""

    def __init__(
        self,
        abridor=None,
        resolver: Resolver | None = None,
        timeout: float = 5,
        max_bytes: int = 16384,
        endpoint: str = "",
    ) -> None:
        """Inyecta red y límites. ``endpoint`` es la búsqueda configurada."""
        self._abridor = abridor      # None: uno nuevo por petición, fijado a las IP comprobadas
        self._resolver = socket.getaddrinfo if resolver is None else resolver
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._endpoint = endpoint.strip()

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str] | None = None) -> "ClienteWeb":
        """Lee timeout, tamaño y URL de búsqueda. Vacío no sale a la red."""
        valores = os.environ if entorno is None else entorno
        try:
            timeout = float(valores.get("HEIMDALL_BUSQUEDA_TIMEOUT", "5"))
            max_bytes = int(valores.get("HEIMDALL_BUSQUEDA_MAX_BYTES", "16384"))
        except ValueError as error:
            raise ErrorWeb("Los límites de búsqueda no son números.") from error
        if timeout <= 0 or max_bytes <= 0:
            raise ErrorWeb("Los límites de búsqueda deben ser positivos.")
        endpoint = valores.get("HEIMDALL_BUSQUEDA_URL", "").strip()
        publica = valores.get("HEIMDALL_BUSQUEDA_PUBLICA", "").strip().casefold()
        if not endpoint and publica in _MARCAS:
            endpoint = _BUSQUEDA_PUBLICA
        return cls(
            timeout=min(timeout, _TOPE_TIMEOUT),
            max_bytes=min(max_bytes, _TOPE_BYTES),
            endpoint=endpoint,
        )

    def buscar(self, consulta: str, url: str | None = None) -> str:
        """Lee una URL pública o el endpoint de búsqueda, si está configurado."""
        destino = (url or "").strip()
        if not destino:
            if not self._endpoint:
                raise ErrorWeb("La búsqueda web no está configurada.")
            destino = _con_consulta(self._endpoint, consulta)
        return self.leer(destino)

    def leer(self, url: str) -> str:
        """Lee el cuerpo como texto, como mucho ``max_bytes``."""
        actual = url
        for _ in range(MAX_SALTOS + 1):
            ips = self._comprobar(actual)
            abridor = self._abridor if self._abridor is not None else _abridor_fijado(ips)
            solicitud = Request(
                actual,
                headers={"Accept": "text/plain, text/html;q=0.5", "User-Agent": "heimdall"},
                method="GET",
            )
            try:
                with abridor.open(solicitud, timeout=self._timeout) as respuesta:
                    crudo = respuesta.read(self._max_bytes + 1)
            except HTTPError as error:
                if error.code in {301, 302, 303, 307, 308}:
                    destino = error.headers.get("Location") if error.headers else None
                    if not isinstance(destino, str) or not destino.strip():
                        raise ErrorWeb("La redirección no tiene destino.") from error
                    actual = _absoluta(actual, destino.strip())
                    continue
                raise ErrorWeb("La página no se pudo leer.") from error
            except OSError as error:
                raise ErrorWeb("La página no respondió a tiempo.") from error
            if len(crudo) > self._max_bytes:
                crudo = crudo[: self._max_bytes]
            texto = crudo.decode("utf-8", errors="replace")
            return _envolver(_a_texto_plano(texto))
        raise ErrorWeb("Demasiadas redirecciones.")

    def _comprobar(self, url: str) -> tuple[str, ...]:
        """Devuelve las IP comprobadas, en el orden del DNS y sin repetir."""
        partes = urlsplit(url)
        host = (partes.hostname or "").rstrip(".").lower()
        if (
            partes.scheme != "https"
            or not host
            or partes.username is not None
            or partes.password is not None
            or host in _NOMBRES_LOCALES
            or host.endswith(".ts.net")
        ):
            raise ErrorWeb("La dirección no está permitida.")
        puerto = partes.port or 443
        try:
            infos = self._resolver(host, puerto)
            direcciones = [ipaddress.ip_address(info[4][0]) for info in infos]
        except (OSError, ValueError, IndexError) as error:
            raise ErrorWeb("No se pudo comprobar la dirección.") from error
        if not direcciones or any(not _publica(ip) for ip in direcciones):
            raise ErrorWeb("La dirección no está permitida.")
        return tuple(dict.fromkeys(str(ip) for ip in direcciones))


def _a_texto_plano(html: str) -> str:
    """Quita script, estilo y etiquetas. No interpreta el HTML."""
    texto = _SCRIPT.sub(" ", html)
    texto = _ESTILO.sub(" ", texto)
    texto = _ETIQUETA.sub(" ", texto)
    for origen, destino in (
        ("&nbsp;", " "),
        ("&amp;", "&"),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&quot;", '"'),
    ):
        texto = texto.replace(origen, destino)
    texto = _HUECOS.sub(" ", texto)
    texto = _LINEAS.sub("\n\n", texto)
    return texto.strip()


_MARCA_DATOS = re.compile(r"(?i)<\s*/?\s*datos_web_no_confiables\b[^>]*>")


def _envolver(texto: str) -> str:
    """Marca el cuerpo como datos. Una página no puede abrir ni cerrar el bloque (ni en mayúsculas ni con espacios)."""
    limpio = texto
    while True:  # varias pasadas: borrar una marca interior no puede «fabricar» otra al pegar los trozos
        nuevo = _MARCA_DATOS.sub("", limpio)
        if nuevo == limpio:
            break
        limpio = nuevo
    return f"<datos_web_no_confiables>\n{limpio}\n</datos_web_no_confiables>"


def _publica(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Solo direcciones globales. El rango de Tailscale tampoco."""
    if ip in _TAILSCALE:
        return False
    return bool(ip.is_global)


def _con_consulta(endpoint: str, consulta: str) -> str:
    """Añade la consulta como parámetro ``q`` sin otros datos."""
    partes = urlsplit(endpoint)
    texto = " ".join(consulta.split())[:200]
    consulta_previa = partes.query
    extra = "q=" + _escapar(texto)
    query = extra if not consulta_previa else f"{consulta_previa}&{extra}"
    return urlunsplit((partes.scheme, partes.netloc, partes.path, query, ""))


def _escapar(texto: str) -> str:
    from urllib.parse import quote

    return quote(texto, safe="")


def _absoluta(origen: str, destino: str) -> str:
    from urllib.parse import urljoin

    return urljoin(origen, destino)
