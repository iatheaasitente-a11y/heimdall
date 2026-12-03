import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app import agente
from app.composicion import crear_composicion
from app.database.connection import sesion_sqlite
from app.database.init_db import inicializar_base_datos
from app.llm import MotorFalso
from app.llm.ollama import MotorOllama

AHORA = datetime(2026, 11, 12, 12, tzinfo=UTC)


@pytest.fixture
def base(tmp_path):
    ruta = tmp_path / "agente.sqlite3"
    inicializar_base_datos(ruta)
    with sesion_sqlite(ruta) as conexion:
        aplicacion = crear_composicion(conexion, lambda: AHORA, MotorFalso([]))
        usuario_id = aplicacion.usuarios.registrar("Usuario").id
    return ruta, usuario_id


def _tarea(base, texto, **opciones):
    ruta, usuario_id = base
    opciones.setdefault("motor", None)
    return agente.ejecutar_tarea(
        texto, usuario_id, database=ruta, reloj=lambda: AHORA, **opciones
    )


def _recordatorios(ruta):
    with sqlite3.connect(ruta) as conexion:
        return conexion.execute("SELECT COUNT(*) FROM recordatorios").fetchone()[0]


def test_consulta_devuelve_json_con_el_resultado(base):
    resultado = _tarea(base, "¿qué tengo hoy?")

    assert resultado["ok"] is True
    assert resultado["tarea"] == "¿qué tengo hoy?"
    assert resultado["motor"] == "reglas"
    assert resultado["necesita_confirmacion"] is False
    assert resultado["resultado"]["datos"]["dia"] == "2026-11-12"
    json.dumps(resultado, ensure_ascii=False, default=str)


def test_operacion_que_cambia_datos_pide_confirmacion_y_no_la_ejecuta(base):
    resultado = _tarea(base, "recuérdame llamar a mamá mañana a las 10")

    assert resultado["ok"] is True
    assert resultado["necesita_confirmacion"] is True
    assert resultado["confirmada"] is False
    assert _recordatorios(base[0]) == 0


def test_confirmar_ejecuta_la_operacion_en_la_misma_llamada(base):
    resultado = _tarea(base, "recuérdame llamar a mamá mañana a las 10", confirmar=True)

    assert resultado["ok"] is True
    assert resultado["confirmada"] is True
    assert resultado["necesita_confirmacion"] is False
    assert resultado["resultado"]["datos"]["mensaje"] == "llamar a mamá"
    assert _recordatorios(base[0]) == 1


def test_confirmar_no_envia_si_cuando_no_hay_nada_que_confirmar(base):
    resultado = _tarea(base, "¿qué tengo hoy?", confirmar=True)

    assert resultado["confirmada"] is False
    with sqlite3.connect(base[0]) as conexion:
        mensajes = conexion.execute("SELECT contenido FROM mensajes").fetchall()
    assert ("sí",) not in mensajes


def test_las_tareas_se_guardan_en_la_conversacion_oficina(base):
    _tarea(base, "¿qué tengo hoy?")
    _tarea(base, "¿qué tengo mañana?")

    with sqlite3.connect(base[0]) as conexion:
        titulos = conexion.execute("SELECT titulo FROM conversaciones").fetchall()
    assert titulos == [("Oficina",)]


@pytest.mark.parametrize(
    ("tarea", "usuario", "error"),
    [
        ("   ", None, "vacía"),
        ("hola", "no-es-un-uuid", "UUID"),
        ("hola", uuid4(), "no existe"),
    ],
)
def test_errores_esperables_se_devuelven_sin_lanzar(base, tarea, usuario, error):
    ruta, usuario_id = base
    resultado = agente.ejecutar_tarea(
        tarea, usuario or usuario_id, database=ruta, motor=None
    )

    assert resultado["ok"] is False
    assert error in resultado["error"]


def test_sin_ollama_sigue_con_reglas(base, monkeypatch):
    motor = MotorOllama(url="http://100.101.102.103:11434", modelo="qwen3:4b")
    monkeypatch.setattr(motor, "disponible", lambda _espera: False)

    resultado = _tarea(base, "¿qué tengo hoy?", motor=motor)

    assert resultado["ok"] is True
    assert resultado["motor"] == "reglas"


def test_con_ollama_disponible_indica_el_modelo(base, monkeypatch):
    motor = MotorOllama(url="http://100.101.102.103:11434", modelo="qwen3:4b")
    monkeypatch.setattr(motor, "disponible", lambda _espera: True)

    resultado = _tarea(base, "¿qué tengo hoy?", motor=motor)

    assert resultado["motor"] == "ollama:qwen3:4b"


def test_configuracion_invalida_se_devuelve_como_error(base, monkeypatch):
    monkeypatch.setenv("HEIMDALL_LLM", "desconocido")
    ruta, usuario_id = base

    resultado = agente.ejecutar_tarea("hola", usuario_id, database=ruta)

    assert resultado["ok"] is False
    assert "HEIMDALL_LLM" in resultado["error"]


def test_cli_imprime_una_linea_json(base, monkeypatch, capsys):
    ruta, usuario_id = base
    monkeypatch.setattr(agente, "crear_motor", lambda: None)
    monkeypatch.setenv("HEIMDALL_USUARIO_ID", str(usuario_id))
    monkeypatch.setenv("HEIMDALL_DATABASE", str(ruta))

    codigo = agente.main(["¿qué tengo hoy?"])

    lineas = capsys.readouterr().out.strip().splitlines()
    assert codigo == 0
    assert len(lineas) == 1
    assert json.loads(lineas[0])["ok"] is True


def test_cli_exige_usuario(monkeypatch, capsys):
    monkeypatch.delenv("HEIMDALL_USUARIO_ID", raising=False)

    with pytest.raises(SystemExit) as salida:
        agente.main(["hola"])

    assert salida.value.code == 2
    assert "HEIMDALL_USUARIO_ID" in capsys.readouterr().err


def test_solo_resumen_no_incluye_titulos_ni_identificadores(base):
    _tarea(base, "recuérdame llamar a mamá mañana a las 10", confirmar=True)

    agenda = _tarea(base, "¿qué tengo mañana?", solo_resumen=True)

    assert "resultado" not in agenda
    assert agenda["resumen"] == "2026-11-13: 0 eventos, 1 recordatorio, 0 hábitos pendientes."
    texto = json.dumps(agenda, ensure_ascii=False)
    assert "mamá" not in texto.replace(agenda["tarea"], "")
    assert str(base[1]) not in texto


def test_solo_resumen_de_una_propuesta_solo_lleva_la_fecha(base):
    resultado = _tarea(base, "recuérdame llamar a mamá mañana a las 10", solo_resumen=True)

    assert resultado["necesita_confirmacion"] is True
    assert resultado["resumen"] == (
        "Propuesta pendiente de que la persona usuaria la confirme (13/11/2026 10:00)."
    )


def test_solo_resumen_al_confirmar(base):
    resultado = _tarea(
        base, "recuérdame llamar a mamá mañana a las 10", confirmar=True, solo_resumen=True
    )

    assert resultado["confirmada"] is True
    assert resultado["resumen"].startswith("Recordatorio guardado para 2026-11-13 10:00")
    assert "mamá" not in resultado["resumen"]


@pytest.mark.parametrize(
    ("salida", "esperado"),
    [
        ({"ok": True, "datos": [{"nombre": "correr"}, {"nombre": "leer"}]}, "Hecho: 2 elementos."),
        ({"ok": True, "datos": {"nombre": "correr", "id": "x"}}, "Hecho."),
        ({"ok": True, "datos": "Texto con el nombre de alguien"}, "Hecho."),
        ({"ok": False, "error": "No he podido interpretar la solicitud."},
         "Heimdall no ha entendido la petición."),
        ({"ok": False, "error": "No encuentro el hábito «correr»."},
         "Heimdall no ha podido hacerlo (falta información o hubo un error)."),
    ],
)
def test_resumir_no_copia_textos(salida, esperado):
    assert agente.resumir(salida) == esperado


def test_cli_solo_resumen(base, monkeypatch, capsys):
    ruta, usuario_id = base
    monkeypatch.setattr(agente, "crear_motor", lambda: None)

    agente.main(["--usuario-id", str(usuario_id), "--database", str(ruta), "--solo-resumen",
                 "¿qué tengo hoy?"])

    salida = json.loads(capsys.readouterr().out)
    assert "resumen" in salida and "resultado" not in salida
