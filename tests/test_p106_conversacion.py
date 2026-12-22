"""P106: conversación natural de Heimdall y Hermes (regresión)."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.agents.conversacional import (
    HERRAMIENTAS_LECTURA,
    MENSAJES_RECIENTES,
    PASOS_CONVERSACION,
    BucleConversacional,
    _recientes,
)
from app.agents.personal import _HERRAMIENTAS_DESTRUCTIVAS, AgentePersonal
from app.composicion import crear_composicion
from app.database.connection import crear_conexion
from app.database.esquema import aplicar_schema
from app.llm.conversacion import (
    DecisionConversacion,
    asistente_actual,
    decision_de_mensaje,
    herramientas_nativas,
    instrucciones_sistema,
    parsear_decision,
)
from app.llm.interfaz import ErrorRespuestaLLM
from app.llm.ollama import TEMPERATURA_CONVERSACION, MotorOllama
from app.tools.base import Herramienta
from app.tools.esquemas import Parametros
from app.tools.registro import RegistroHerramientas

AHORA = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
NUEVAS_DE_LECTURA = {
    "habitos_listar",
    "habitos_progreso_del_dia",
    "habitos_racha",
    "agenda_proximo_evento",
    "agenda_huecos_libres",
    "agenda_consultar_evento",
    "agenda_eventos_del_dia",
    "objetivos_listar",
    "recordatorios_listar",
    "recordatorios_pendientes_del_dia",
    "resumen_del_dia",
    "nba_consultar",
}
DEFINICION = {
    "name": "habitos_listar",
    "description": "Lista los hábitos",
    "parameters": {"type": "object", "properties": {}},
}


def _respuesta(mensaje):
    respuesta = MagicMock()
    respuesta.read.return_value = json.dumps({"message": mensaje}).encode("utf-8")
    respuesta.__enter__.return_value = respuesta
    return respuesta


def _conversar(mensaje, monkeypatch, asistente=None):
    if asistente is None:
        monkeypatch.delenv("HEIMDALL_ASISTENTE", raising=False)
    else:
        monkeypatch.setenv("HEIMDALL_ASISTENTE", asistente)
    motor = MotorOllama("http://127.0.0.1:11434", "qwen3:8b", 5)
    with patch("app.llm.ollama.urlopen", return_value=_respuesta(mensaje)) as abrir:
        decision = motor.conversar(
            [{"role": "user", "content": "hola"}], [DEFINICION]
        )
    enviado = json.loads(abrir.call_args.args[0].data.decode("utf-8"))
    return decision, enviado


# --- Ollama: think false y tools nativo -----------------------------------


def test_conversar_apaga_el_pensamiento_y_usa_tools_nativo(monkeypatch):
    decision, enviado = _conversar(
        {"role": "assistant", "content": "¡Hola! ¿Qué tal?"}, monkeypatch
    )
    assert decision == DecisionConversacion("charlar", "¡Hola! ¿Qué tal?")
    assert enviado["think"] is False
    assert "format" not in enviado
    assert enviado["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "habitos_listar",
                "description": "Lista los hábitos",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    sistema = enviado["messages"][0]
    assert sistema["role"] == "system"
    assert "habitos_listar" not in sistema["content"]  # ya no van en el prompt
    assert enviado["options"]["temperature"] == TEMPERATURA_CONVERSACION
    assert 0.3 <= TEMPERATURA_CONVERSACION <= 0.8


def test_conversar_lee_tool_calls(monkeypatch):
    decision, _ = _conversar(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"function": {"name": "habitos_racha", "arguments": {"habito": "agua"}}}
            ],
        },
        monkeypatch,
    )
    assert decision == DecisionConversacion(
        "herramienta", "", "habitos_racha", {"habito": "agua"}
    )


def test_conversar_vacio_es_error_y_no_charla_en_blanco(monkeypatch):
    with pytest.raises(ErrorRespuestaLLM):
        _conversar({"role": "assistant", "content": "<think>…</think>"}, monkeypatch)


def test_interpretar_tambien_apaga_el_pensamiento():
    motor = MotorOllama("http://127.0.0.1:11434", "qwen3:8b", 5)
    crudo = {"content": json.dumps({"intencion": "x", "campos": {}, "confianza": 1})}
    with patch("app.llm.ollama.urlopen", return_value=_respuesta(crudo)) as abrir:
        motor.interpretar([{"role": "user", "content": "hola"}], [])
    assert json.loads(abrir.call_args.args[0].data.decode("utf-8"))["think"] is False


# --- Lectura del mensaje y parseo flexible --------------------------------


def test_argumentos_en_texto_json():
    decision = decision_de_mensaje(
        {"tool_calls": [{"function": {"name": "dia_ver", "arguments": '{"fecha": "hoy"}'}}]}
    )
    assert decision.campos == {"fecha": "hoy"}


def test_el_json_antiguo_sigue_valiendo_y_se_quita_el_pensamiento():
    antiguo = json.dumps(
        {"accion": "charlar", "texto": "<think>a ver</think>Buenas", "herramienta": "", "campos": {}}
    )
    assert decision_de_mensaje({"content": antiguo}).texto == "Buenas"
    assert decision_de_mensaje({"content": "<think>x</think> Buenas tardes"}).texto == (
        "Buenas tardes"
    )


@pytest.mark.parametrize(
    ("datos", "esperada"),
    [
        ({"texto": "hola"}, DecisionConversacion("charlar", "hola")),
        ({"respuesta": "hola", "extra": 1}, DecisionConversacion("charlar", "hola")),
        (
            {"herramienta": "dia_ver"},
            DecisionConversacion("herramienta", "", "dia_ver", {}),
        ),
        (
            {"action": "tool", "tool": "dia_ver", "arguments": {"fecha": "hoy"}},
            DecisionConversacion("herramienta", "", "dia_ver", {"fecha": "hoy"}),
        ),
        (
            {"accion": "herramienta", "texto": "", "herramienta": "dia_ver", "campos": None},
            DecisionConversacion("herramienta", "", "dia_ver", {}),
        ),
    ],
)
def test_parsear_decision_tolera_huecos_y_sinonimos(datos, esperada):
    assert parsear_decision(datos) == esperada


@pytest.mark.parametrize(
    "datos",
    [
        [],
        {},
        {"accion": "herramienta"},
        {"accion": "bailar", "texto": "x"},
        {"herramienta": "dia_ver", "campos": [1]},
    ],
)
def test_parsear_decision_sigue_rechazando_lo_inservible(datos):
    with pytest.raises((TypeError, ValueError)):
        parsear_decision(datos)


def test_herramientas_nativas_sin_parametros_da_objeto_vacio():
    nativa = herramientas_nativas([{"name": "hora_actual", "description": "hora"}])
    assert nativa[0]["function"]["parameters"] == {"type": "object", "properties": {}}


# --- Herramientas de lectura, pasos e historial ---------------------------


def test_las_12_de_lectura_existen_y_no_son_destructivas(monkeypatch):
    monkeypatch.delenv("HEIMDALL_HERRAMIENTAS_OFICINA", raising=False)
    conexion = crear_conexion(":memory:")
    aplicar_schema(conexion)
    nombres = {
        herramienta.nombre
        for herramienta in crear_composicion(conexion, lambda: AHORA).herramientas.listar()
    }
    assert len(nombres) == 33
    assert NUEVAS_DE_LECTURA <= HERRAMIENTAS_LECTURA
    opcionales = {"oficina_estado", "nba_consultar"}  # solo con oficina o fuente NBA
    assert HERRAMIENTAS_LECTURA - opcionales <= nombres
    assert not HERRAMIENTAS_LECTURA & _HERRAMIENTAS_DESTRUCTIVAS
    for nombre in HERRAMIENTAS_LECTURA:
        assert not nombre.endswith(
            ("_crear", "_cancelar", "_anotar", "_guardar", "_olvidar", "_pausar", "_reanudar",
             "_reprogramar", "_completar_evento", "_registrar_progreso", "_actualizar_progreso", "_programar")
        )


def test_pasos_y_mensajes_recientes():
    assert PASOS_CONVERSACION == 5
    assert MENSAJES_RECIENTES == 20
    historial = [{"role": "system", "content": "contexto"}] + [
        {"role": "user", "content": str(numero)} for numero in range(30)
    ]
    recientes = _recientes(historial)
    assert recientes[0] == {"role": "system", "content": "contexto"}
    assert [m["content"] for m in recientes[1:]] == [str(n) for n in range(10, 30)]


class _Vacio(Parametros):
    pass


class _Motor:
    def __init__(self, decisiones):
        self._decisiones = list(decisiones)
        self.vistos = []

    def conversar(self, historial, herramientas):
        self.vistos.append(list(historial))
        return self._decisiones.pop(0)


def test_una_lectura_se_resume_en_lenguaje_natural():
    registro = RegistroHerramientas()
    registro.registrar(
        Herramienta(
            "recordatorios_pendientes_del_dia",
            "pendientes",
            _Vacio,
            lambda _u, _a: [{"id": "1f2e", "texto": "llamar al dentista"}],
        )
    )
    motor = _Motor(
        [
            DecisionConversacion("herramienta", "", "recordatorios_pendientes_del_dia", {}),
            DecisionConversacion("charlar", "Hoy te queda llamar al dentista."),
        ]
    )
    agente = AgentePersonal(registro, bucle=BucleConversacional(motor, registro))
    salida = agente.procesar(uuid4(), uuid4(), "¿qué me queda hoy?")
    assert salida == {"ok": True, "datos": "Hoy te queda llamar al dentista."}


def test_cuatro_lecturas_seguidas_aun_dejan_contestar():
    registro = RegistroHerramientas()
    registro.registrar(Herramienta("habitos_racha", "racha", _Vacio, lambda _u, _a: 3))
    lectura = DecisionConversacion("herramienta", "", "habitos_racha", {})
    motor = _Motor([lectura] * (PASOS_CONVERSACION - 1) + [DecisionConversacion("charlar", "Llevas 3 días.")])
    agente = AgentePersonal(registro, bucle=BucleConversacional(motor, registro))
    assert agente.procesar(uuid4(), uuid4(), "racha")["datos"] == "Llevas 3 días."


# --- Identidad: Hermes no es Heimdall -------------------------------------


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("hermes", "hermes"), (" Hermes ", "hermes"), ("heimdall", "heimdall"), ("", "heimdall"), ("otro", "heimdall")],
)
def test_asistente_actual(valor, esperado):
    assert asistente_actual(valor) == esperado


def test_identidades_separadas(monkeypatch):
    _, heimdall = _conversar({"content": "hola"}, monkeypatch)
    _, hermes = _conversar({"content": "hola"}, monkeypatch, asistente="hermes")
    sistema_heimdall = heimdall["messages"][0]["content"]
    sistema_hermes = hermes["messages"][0]["content"]
    assert sistema_heimdall.startswith("Eres Heimdall")
    assert sistema_hermes.startswith("Eres Hermes")
    assert "No eres Heimdall" in sistema_hermes
    assert "Eres Heimdall" not in sistema_hermes
    assert instrucciones_sistema("hermes") == sistema_hermes


@pytest.mark.parametrize(
    ("nombre", "campos"),
    [
        ("memoria_olvidar", {"memoria_id": "00000000-0000-0000-0000-000000000001"}),
        ("agenda_cancelar_evento", {"evento_id": "00000000-0000-0000-0000-000000000002"}),
    ],
)
def test_una_tool_call_destructiva_pide_confirmacion_y_no_se_ejecuta(nombre, campos):
    """Grok (P84): ni el tools nativo ni el parseo flexible saltan la confirmación."""
    ejecutadas = []

    clave = next(iter(campos))
    esquema = type("_Uno", (Parametros,), {"__annotations__": {clave: str}})

    registro = RegistroHerramientas()
    registro.registrar(
        Herramienta(nombre, "borra", esquema, lambda _u, a: ejecutadas.append(a) or "hecho")
    )
    decision = decision_de_mensaje(
        {"tool_calls": [{"function": {"name": nombre, "arguments": json.dumps(campos)}}]}
    )
    motor = _Motor([decision])
    agente = AgentePersonal(registro, bucle=BucleConversacional(motor, registro))
    salida = agente.procesar(uuid4(), uuid4(), "bórralo")
    assert ejecutadas == []
    assert salida["ok"] is False
    assert salida["confirmacion_pendiente"]["herramienta"] == nombre
