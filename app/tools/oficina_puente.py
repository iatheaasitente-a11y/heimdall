"""Puente opcional hacia la oficina. Apagado salvo bandera explícita."""

import ipaddress
import os
from collections.abc import Mapping
from urllib.parse import urlsplit
from urllib.request import Request

from app.tools.web_segura import ErrorWeb

_TAILSCALE = ipaddress.ip_network((0x64400000, 10))
_NOMBRES = {"localhost", "host.docker.internal"}


def oficina_activada(entorno: Mapping[str, str] | None = None) -> bool:
    """``True`` solo si la bandera vale 1, true, si u on.

    Por defecto está apagada: aislamiento total respecto de la oficina.
    """
    valores = os.environ if entorno is None else entorno
    marca = valores.get("HEIMDALL_HERRAMIENTAS_OFICINA", "0").strip().casefold()
    return marca in {"1", "true", "si", "sí", "on"}


def leer_estado(url: str, abridor, timeout: float = 2, max_bytes: int = 2048) -> str:
    """Lee un estado local. Rechaza direcciones públicas.

    Raises:
        ErrorWeb: Si la URL no es local o la lectura falla.
    """
    _exigir_local(url)
    solicitud = Request(url, method="GET", headers={"Accept": "text/plain"})
    try:
        with abridor.open(solicitud, timeout=timeout) as respuesta:
            crudo = respuesta.read(max_bytes + 1)
    except OSError as error:
        raise ErrorWeb("No se pudo leer el estado de la oficina.") from error
    return crudo[:max_bytes].decode("utf-8", errors="replace")


def _exigir_local(url: str) -> None:
    partes = urlsplit(url.strip())
    host = (partes.hostname or "").rstrip(".").lower()
    if partes.scheme not in {"http", "https"} or not host or partes.username:
        raise ErrorWeb("La URL de oficina no está permitida.")
    if host in _NOMBRES or _es_etiqueta(host):
        return
    try:
        ip = ipaddress.ip_address(host)
    except ValueError as error:
        raise ErrorWeb("La URL de oficina no está permitida.") from error
    if ip in _TAILSCALE or ip.is_loopback or (ip.is_private and not ip.is_link_local):
        return
    raise ErrorWeb("La URL de oficina no está permitida.")


def _es_etiqueta(host: str) -> bool:
    """Un solo nombre de la red de casa, sin puntos ni dominio público."""
    if "." in host or not host:
        return False
    return all(trozo.isalnum() or trozo == "-" for trozo in host.split("-")) and host[0].isalnum()
