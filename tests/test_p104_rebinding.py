"""P104: la conexión va a las IP ya comprobadas; un segundo DNS (rebinding) no cuenta."""

import socket

import pytest

from app.tools import web_segura as ws

PUBLICA = "93.184.216.34"


class _Contexto:
    def __init__(self):
        self.nombres = []

    def wrap_socket(self, crudo, server_hostname=None):
        self.nombres.append(server_hostname)
        return crudo


def test_conexion_fijada_no_vuelve_a_resolver(monkeypatch):
    llamadas = []

    def sin_dns(*args, **kwargs):
        raise AssertionError("no debe resolver otra vez")

    def conectar(direccion, timeout=None, *args):
        llamadas.append(direccion)
        return object()

    monkeypatch.setattr(socket, "getaddrinfo", sin_dns)
    monkeypatch.setattr(socket, "create_connection", conectar)
    ctx = _Contexto()
    c = ws._ConexionFijada("ejemplo.com", ips=(PUBLICA,), timeout=3, context=ctx)
    c.connect()
    assert llamadas == [(PUBLICA, 443)]
    assert ctx.nombres == ["ejemplo.com"]   # SNI y certificado con el nombre, no con la IP


def test_prueba_la_siguiente_ip_si_una_falla(monkeypatch):
    vistas = []

    def conectar(direccion, timeout=None, *args):
        vistas.append(direccion[0])
        if direccion[0] == "1.1.1.1":
            raise OSError("caída")
        return object()

    monkeypatch.setattr(socket, "create_connection", conectar)
    c = ws._ConexionFijada("ejemplo.com", ips=("1.1.1.1", PUBLICA), timeout=3, context=_Contexto())
    c.connect()
    assert vistas == ["1.1.1.1", PUBLICA]


def test_sin_ips_no_conecta():
    c = ws._ConexionFijada("ejemplo.com", ips=(), timeout=3, context=_Contexto())
    with pytest.raises(OSError):
        c.connect()


def test_comprobar_devuelve_las_ips_y_leer_fija_el_abridor(monkeypatch):
    def resolver(host, puerto):
        return [(0, 0, 0, "", (PUBLICA, puerto)), (0, 0, 0, "", (PUBLICA, puerto))]

    vistos = []

    class _Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n):
            return b"<p>hola</p>"

    class _Abridor:
        def open(self, solicitud, timeout=None):
            return _Respuesta()

    def fijado(ips):
        vistos.append(ips)
        return _Abridor()

    monkeypatch.setattr(ws, "_abridor_fijado", fijado)
    cliente = ws.ClienteWeb(resolver=resolver)
    assert cliente._comprobar("https://ejemplo.com/") == (PUBLICA,)
    assert "hola" in cliente.leer("https://ejemplo.com/")
    assert vistos == [(PUBLICA,)]


def test_rebinding_a_privada_se_rechaza_antes_de_conectar():
    def resolver(host, puerto):
        return [(0, 0, 0, "", ("127.0.0.1", puerto))]

    with pytest.raises(ws.ErrorWeb):
        ws.ClienteWeb(resolver=resolver).leer("https://ejemplo.com/")


def test_abridor_sin_proxies_y_con_conexion_fijada():
    abridor = ws._abridor_fijado((PUBLICA,))
    tipos = {type(h).__name__ for h in abridor.handlers}
    assert "_HTTPSFijado" in tipos
    proxies = [h for h in abridor.handlers if type(h).__name__ == "ProxyHandler"]
    assert all(not h.proxies for h in proxies)
