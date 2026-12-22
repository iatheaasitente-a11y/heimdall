import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app import bot_telegram
from app.composicion import crear_composicion
from app.database.connection import sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.telegram.configuracion import ConfiguracionTelegram

AHORA = datetime(2026, 12, 3, 12, tzinfo=UTC)
ENTORNO = {
    "TELEGRAM_BOT_TOKEN": "credencial-prueba",
    "TELEGRAM_CHAT_ID": "123",
    "HEIMDALL_USUARIO_ID": "",
}


class Transporte:
    """Telegram falso: guarda lo enviado y devuelve las actualizaciones dadas."""

    def __init__(self, actualizaciones=()):
        self.actualizaciones = list(actualizaciones)
        self.enviados = []

    def __call__(self, solicitud, timeout):
        metodo = solicitud.full_url.rsplit("/", 1)[-1]
        cuerpo = json.loads(solicitud.data.decode("utf-8"))
        if metodo == "getUpdates":
            resultado, self.actualizaciones = self.actualizaciones, []
            return json.dumps({"ok": True, "result": resultado}).encode()
        if "chat_id" in cuerpo:
            cuerpo["chat_id"] = str(cuerpo["chat_id"])
        self.enviados.append((metodo, cuerpo))
        return b'{"ok": true, "result": {}}'


@pytest.fixture
def base(tmp_path):
    ruta = tmp_path / "bot.sqlite3"
    inicializar_base_datos(ruta)
    with sesion_sqlite(ruta) as conexion:
        aplicacion = crear_composicion(conexion, lambda: AHORA, None)
        usuario_id = aplicacion.usuarios.registrar("Usuario").id
        aplicacion.recordatorios.programar(
            usuario_id, "regar las plantas", AHORA + timedelta(minutes=5)
        )
        conexion.commit()
    return str(ruta), usuario_id


def test_leer_configuracion_desde_el_entorno(base):
    ruta, usuario_id = base
    entorno = {**ENTORNO, "HEIMDALL_USUARIO_ID": str(usuario_id), "HEIMDALL_DATABASE": ruta}

    configuracion, usuario, database = bot_telegram.leer_configuracion(entorno)

    assert configuracion.habilitada
    assert configuracion.chat_ids == frozenset({"123"})
    assert usuario == usuario_id
    assert database == ruta


def test_base_de_datos_por_defecto():
    entorno = {**ENTORNO, "HEIMDALL_USUARIO_ID": str(uuid4())}

    *_, database = bot_telegram.leer_configuracion(entorno)

    assert database.endswith("heimdall.sqlite3")


@pytest.mark.parametrize(
    ("cambio", "error"),
    [
        ({"TELEGRAM_BOT_TOKEN": ""}, "TELEGRAM_BOT_TOKEN"),
        ({"TELEGRAM_CHAT_ID": "no-es-un-id"}, "TELEGRAM_CHAT_ID"),
        ({"HEIMDALL_USUARIO_ID": ""}, "HEIMDALL_USUARIO_ID"),
        ({"HEIMDALL_USUARIO_ID": "abc"}, "UUID"),
    ],
)
def test_falta_configuracion(cambio, error):
    entorno = {**ENTORNO, "HEIMDALL_USUARIO_ID": str(uuid4()), **cambio}

    with pytest.raises(bot_telegram.ErrorArranque, match=error):
        bot_telegram.leer_configuracion(entorno)


def _configuracion():
    return ConfiguracionTelegram("credencial-prueba", frozenset({"123"}))


def test_una_vuelta_envia_recordatorios_vencidos_y_los_marca(base):
    ruta, usuario_id = base
    transporte = Transporte()

    bot_telegram.ejecutar_bot(
        _configuracion(), usuario_id, ruta,
        reloj=lambda: AHORA + timedelta(minutes=10),
        vueltas=1, transporte=transporte, pausar=lambda _s: None, espera=1,
    )

    textos = [cuerpo["text"] for metodo, cuerpo in transporte.enviados if metodo == "sendMessage"]
    assert "Recordatorio: regar las plantas" in textos
    assert any(texto.startswith("¿Cómo amaneces?") for texto in textos)
    assert len(textos) == 2
    transporte2 = Transporte()
    bot_telegram.ejecutar_bot(
        _configuracion(), usuario_id, ruta,
        reloj=lambda: AHORA + timedelta(minutes=11),
        vueltas=1, transporte=transporte2, pausar=lambda _s: None, espera=1,
    )
    assert transporte2.enviados == []  # ya quedó marcado como enviado


def test_una_vuelta_responde_a_un_mensaje_del_chat_permitido(base):
    ruta, usuario_id = base
    mensaje = {
        "update_id": 1,
        "message": {"chat": {"id": 123, "type": "private"}, "from": {"id": 123}, "text": "hola"},
    }
    transporte = Transporte([mensaje])

    bot_telegram.ejecutar_bot(
        _configuracion(), usuario_id, ruta, reloj=lambda: AHORA,
        vueltas=1, transporte=transporte, pausar=lambda _s: None, espera=1,
    )

    respuestas = [cuerpo for metodo, cuerpo in transporte.enviados if metodo == "sendMessage"]
    assert len(respuestas) == 2
    assert {cuerpo["chat_id"] for cuerpo in respuestas} == {"123"}
    assert any("zona horaria" in cuerpo["text"] for cuerpo in respuestas)
    assert any(cuerpo["text"].startswith("¿Cómo amaneces?") for cuerpo in respuestas)


def test_usuario_inexistente_no_arranca(base):
    ruta, _ = base

    with pytest.raises(bot_telegram.ErrorArranque, match="ningún usuario"):
        bot_telegram.ejecutar_bot(
            _configuracion(), uuid4(), ruta, vueltas=1,
            transporte=Transporte(), pausar=lambda _s: None, espera=1,
        )


def test_main_sin_configuracion_explica_que_falta(monkeypatch, capsys):
    for variable in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "HEIMDALL_USUARIO_ID"):
        monkeypatch.delenv(variable, raising=False)

    assert bot_telegram.main() == 2
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err
