"""P95: notas de voz en Telegram con el servicio de voz local (falso; sin red ni Telegram)."""

import io
import json
import logging
import sqlite3
import urllib.error
from urllib.request import Request

import pytest

from app.database.esquema import aplicar_schema
from app.repositories.sqlite_conversaciones import (
    RepositorioConversacionesSQLite,
    RepositorioMensajesSQLite,
)
from app.repositories.sqlite_usuarios import RepositorioUsuariosSQLite
from app.services.conversaciones import ServicioConversaciones
from app.services.usuarios import ServicioUsuarios
from app.telegram import conector as modulo
from app.telegram import voz as modvoz
from app.telegram.conector import ErrorHTTPTelegram
from tests.test_telegram import TransporteFalso, _actualizacion, _conector


@pytest.fixture
def entorno():
    """La misma base en memoria que tests/test_telegram.py."""
    conexion = sqlite3.connect(":memory:")
    conexion.row_factory = sqlite3.Row
    aplicar_schema(conexion)
    repositorio = RepositorioUsuariosSQLite(conexion)
    usuarios = ServicioUsuarios(repositorio)
    conversaciones = ServicioConversaciones(
        repositorio, RepositorioConversacionesSQLite(conexion), RepositorioMensajesSQLite(conexion)
    )
    try:
        yield conexion, usuarios, conversaciones, usuarios.registrar("Usuario de prueba")
    finally:
        conexion.close()

OK = b'{"ok":true,"result":{}}'


class VozFalsa:
    def __init__(self, texto="¿qué tengo mañana?", falla=False):
        self.texto, self.falla, self.oidos, self.hablados = texto, falla, [], []

    def a_texto(self, audio, idioma="es"):
        if self.falla:
            raise modvoz.ErrorVoz("no contesta")
        self.oidos.append(audio)
        return self.texto

    def a_voz(self, texto):
        self.hablados.append(texto)
        return b"OggS-falso"


def _nota(chat_id=123, segundos=3, tamano=100):
    return {
        "message": {
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id},
            "voice": {"file_id": "f1", "duration": segundos, "file_size": tamano},
        }
    }


def _con_voz(entorno, transporte, voz):
    c = _conector(entorno, transporte=transporte)
    c._voz = voz
    _, usuarios, _, usuario = entorno
    usuarios.cambiar_preferencia(usuario.id, "telegram_zona_confirmada", True)
    return c


def _textos(transporte):
    salida = []
    for solicitud, _ in transporte.solicitudes:
        if solicitud.full_url.endswith("/sendMessage"):
            salida.append(json.loads(solicitud.data)["text"])
    return salida


def test_nota_de_chat_permitido_se_entiende_y_se_contesta_tambien_con_voz(entorno):
    transporte = TransporteFalso(
        [b'{"ok":true,"result":{"file_path":"voice/f1.oga"}}', b"AUDIO-OGG"] + [OK] * 10
    )
    voz = VozFalsa()
    conector = _con_voz(entorno, transporte, voz)

    conector.procesar_actualizacion(_nota(), 15)

    urls = [s.full_url for s, _ in transporte.solicitudes]
    assert urls[0].endswith("/getFile")
    assert "/file/botcredencial-prueba/voice/f1.oga" in urls[1]
    assert voz.oidos == [b"AUDIO-OGG"]
    assert "🎙️ He entendido: «¿qué tengo mañana?»" in _textos(transporte)
    assert conector._router.llamadas[0][2] == "¿qué tengo mañana?"
    voces = [s for s, _ in transporte.solicitudes if s.full_url.endswith("/sendVoice")]
    assert len(voces) == 1 and b"OggS-falso" in voces[0].data
    assert voz.hablados and not conector._por_voz


def test_texto_normal_no_se_habla(entorno):
    transporte = TransporteFalso([OK] * 10)
    voz = VozFalsa()
    conector = _con_voz(entorno, transporte, voz)
    conector.procesar_actualizacion(_actualizacion(texto="hola"), 15)

    assert voz.hablados == []
    assert not any(s.full_url.endswith("/sendVoice") for s, _ in transporte.solicitudes)


def test_chat_no_permitido_ni_se_descarga(entorno):
    transporte = TransporteFalso([OK] * 5)
    voz = VozFalsa()
    conector = _con_voz(entorno, transporte, voz)

    conector.procesar_actualizacion(_nota(chat_id=999), 15)

    assert transporte.solicitudes == []
    assert voz.oidos == []


def test_sin_servicio_de_voz_lo_dice(entorno):
    transporte = TransporteFalso([OK] * 5)
    conector = _con_voz(entorno, transporte, None)

    conector.procesar_actualizacion(_nota(), 15)

    assert _textos(transporte) == [modulo.SIN_VOZ]
    assert conector._router.llamadas == []


def test_nota_larga_o_servicio_caido(entorno):
    transporte = TransporteFalso([OK] * 5)
    conector = _con_voz(entorno, transporte, VozFalsa())
    conector.procesar_actualizacion(_nota(segundos=modvoz.MAX_SEGUNDOS + 1), 15)
    assert "demasiado larga" in _textos(transporte)[0]
    assert not any(s.full_url.endswith("/getFile") for s, _ in transporte.solicitudes)

    transporte = TransporteFalso([b'{"ok":true,"result":{"file_path":"v.oga"}}', b"A"] + [OK] * 5)
    conector = _con_voz(entorno, transporte, VozFalsa(falla=True))
    conector.procesar_actualizacion(_nota(), 15)
    assert "no responde" in _textos(transporte)[0]
    assert conector._router.llamadas == []


def test_codigo_http_en_el_registro_sin_token(entorno, caplog):
    class Conflicto:
        def __call__(self, solicitud, timeout):
            raise ErrorHTTPTelegram(409)

    conector = _conector(entorno, transporte=Conflicto())
    with caplog.at_level(logging.ERROR), pytest.raises(modulo.ErrorTelegram):
        conector.obtener_actualizaciones(10, 15)
    assert "getUpdates (HTTP 409)" in caplog.text
    assert "credencial-prueba" not in caplog.text


def test_transporte_urllib_da_el_codigo(monkeypatch):
    def falla(solicitud, timeout):
        raise urllib.error.HTTPError(solicitud.full_url, 401, "no", {}, io.BytesIO(b""))

    monkeypatch.setattr(modulo, "urlopen", falla)
    with pytest.raises(ErrorHTTPTelegram) as error:
        modulo._transporte_urllib(Request("https://api.telegram.org/botSECRETO/getMe"), 5)
    assert error.value.codigo == 401
    assert "SECRETO" not in str(error.value)


def test_multipart():
    cuerpo, tipo = modulo._multipart({"chat_id": "1"}, ("voice", b"OggS", "audio/ogg"))
    frontera = tipo.split("boundary=")[1]
    assert cuerpo.startswith(f"--{frontera}\r\n".encode())
    assert cuerpo.endswith(f"--{frontera}--\r\n".encode())


class _Respuesta(io.BytesIO):
    pass


def test_cliente_solo_local_y_formatos():
    assert modvoz.ClienteVoz.desde_entorno({}) is None
    assert modvoz.ClienteVoz.desde_entorno({modvoz.ENTORNO: "https://voz.example.com"}) is None
    assert modvoz.ClienteVoz.desde_entorno({modvoz.ENTORNO: "http://voz:8770/"}).url == "http://voz:8770"
    for mal in ("http://a.b/", "https://voz/", "http://u@voz/"):
        assert not modvoz.es_local(mal)
    pedidas = []

    def abrir(solicitud, timeout):
        pedidas.append(solicitud.full_url)
        return b'{"texto": " hola "}' if "/stt" in solicitud.full_url else b"OggS1"

    c = modvoz.ClienteVoz("http://voz:8770", abrir=abrir)
    assert c.a_texto(b"a") == "hola"
    assert c.a_voz("x" * 5000) == b"OggS1"
    assert pedidas == ["http://voz:8770/stt?idioma=es", "http://voz:8770/tts?formato=ogg"]
    with pytest.raises(modvoz.ErrorVoz):
        modvoz.ClienteVoz("http://voz:8770", abrir=lambda s, t: b"RIFF").a_voz("hola")
    with pytest.raises(modvoz.ErrorVoz):
        c.a_texto(b"")
