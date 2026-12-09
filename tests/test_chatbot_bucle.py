import json
from datetime import UTC, datetime

import pytest

from app import chatbot
from app.composicion import crear_composicion
from app.database.connection import sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.llm import MotorFalso


def _lanzar(monkeypatch, tmp_path, *argumentos):
    ruta = tmp_path / "heimdall.sqlite3"
    monkeypatch.setattr(
        "sys.argv", ["chatbot", "--database", str(ruta), *argumentos]
    )
    monkeypatch.setattr(chatbot, "crear_motor", lambda: MotorFalso([]))
    chatbot.main()
    return ruta


def test_chatbot_crea_usuario_y_termina_con_salir(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("builtins.input", lambda _prompt: "/salir")

    _lanzar(monkeypatch, tmp_path, "--nombre", "Prueba")

    salida = capsys.readouterr().out
    assert "Usuario creado:" in salida
    assert "Escribe /salir para terminar." in salida


def test_chatbot_termina_al_acabarse_la_entrada(monkeypatch, tmp_path, capsys):
    def sin_entrada(_prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", sin_entrada)

    _lanzar(monkeypatch, tmp_path, "--nombre", "Prueba")

    assert "Usuario creado:" in capsys.readouterr().out


def test_chatbot_ignora_lineas_vacias_y_responde_en_json(monkeypatch, tmp_path, capsys):
    entradas = iter(["", "   ", "¿qué tengo hoy?", "/salir"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(entradas))

    _lanzar(monkeypatch, tmp_path, "--nombre", "Prueba")

    lineas_json = [
        linea
        for linea in capsys.readouterr().out.splitlines()
        if linea.startswith("{")
    ]
    assert len(lineas_json) == 1
    assert "ok" in json.loads(lineas_json[0])


def test_chatbot_mensaje_exige_usuario_id(monkeypatch, tmp_path):
    ruta = tmp_path / "heimdall.sqlite3"
    monkeypatch.setattr(
        "sys.argv", ["chatbot", "--database", str(ruta), "--mensaje", "hola"]
    )

    with pytest.raises(SystemExit) as salida:
        chatbot.main()

    assert salida.value.code == 2


def test_procesar_turno_devuelve_error_interno_si_falla_el_router(tmp_path):
    ruta = tmp_path / "heimdall.sqlite3"
    inicializar_base_datos(ruta)
    with sesion_sqlite(ruta) as conexion:
        aplicacion = crear_composicion(
            conexion, reloj=lambda: datetime.now(UTC), motor=MotorFalso([])
        )
        usuario = aplicacion.usuarios.registrar("Prueba")
        conversacion = aplicacion.conversaciones.iniciar_conversacion(
            usuario.id, "Prueba"
        )

        def roto(*_args, **_kwargs):
            raise TypeError("fallo simulado")

        aplicacion.router.procesar = roto

        salida, guardada = chatbot.procesar_turno(
            aplicacion, conexion, usuario.id, conversacion.id, "hola"
        )

    assert salida["ok"] is False
    assert "error interno" in salida["error"]
    assert guardada is True
