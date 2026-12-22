"""Día de 24 h, memoria FTS5, atajos, web, respaldo y bandera de oficina."""

import ipaddress
import socket
from datetime import UTC, datetime
from email.message import Message
from urllib.error import HTTPError
from uuid import uuid4

import pytest

from app.agents.conversacional import BucleConversacional
from app.agents.personal import AgentePersonal
from app.composicion import crear_composicion
from app.database.connection import crear_conexion
from app.database.esquema import aplicar_schema
from app.llm.conversacion import DecisionConversacion
from app.llm.interfaz import MotorLLM, RespuestaEstructurada
from app.llm.respaldo import MotorConRespaldo
from app.tools.oficina_puente import oficina_activada
from app.tools.registro import RegistroHerramientas
from app.tools.web_segura import ClienteWeb, ErrorWeb

AHORA = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)
PUBLICA = str(ipaddress.ip_address(134744072))
PRIVADA = str(ipaddress.ip_address(167772161))


@pytest.fixture
def aplicacion():
    conexion = crear_conexion(":memory:")
    aplicar_schema(conexion)
    return crear_composicion(conexion, lambda: AHORA)


def test_celdas_memoria_y_atajos_no_mezclan_personas(aplicacion):
    una = aplicacion.usuarios.registrar("Uno")
    otra = aplicacion.usuarios.registrar("Otra")
    vista = aplicacion.dia.ver(una.id, "2026-12-20")
    assert vista["huecos"] == list(range(24))
    pendiente = aplicacion.dia.anotar(
        una.id, "2026-12-20", 9, "leer", confirmar=False
    )
    assert "confirmacion" in pendiente
    assert aplicacion.dia.ver(una.id, "2026-12-20")["huecos"] == list(range(24))
    aplicacion.dia.anotar(una.id, "2026-12-20", 9, "leer", confirmar=True)
    assert 9 not in aplicacion.dia.ver(una.id, "2026-12-20")["huecos"]

    guardada = aplicacion.memorias.guardar(
        una.id, "semantica", "color de prueba azul", confirmar=True
    )
    assert aplicacion.memorias.buscar(otra.id, "azul") == []
    encontradas = aplicacion.memorias.buscar(una.id, "azul")
    assert encontradas[0]["id"] == guardada["id"]
    conversacion = uuid4()
    salida = aplicacion.router.procesar(
        una.id, conversacion, "/memoria azul", ()
    )
    assert salida["ok"] is True
    assert "azul" in salida["datos"]
    olvido = aplicacion.router.procesar(
        una.id, conversacion, f"/olvida {guardada['id']}", ()
    )
    assert olvido["confirmacion_pendiente"]["herramienta"] == "memoria_olvidar"
    assert aplicacion.memorias.buscar(una.id, "azul")
    aplicacion.router.procesar(
        una.id,
        conversacion,
        "sí",
        (
            {
                "role": "assistant",
                "content": __import__("json").dumps(olvido, ensure_ascii=False),
            },
        ),
    )
    assert aplicacion.memorias.buscar(una.id, "azul") == []


def test_aviso_nocturno_respeta_silencio_y_una_vez(aplicacion):
    persona = aplicacion.usuarios.registrar("Uno")
    assert aplicacion.dia.aviso_nocturno(persona.id, AHORA)
    aplicacion.usuarios.cambiar_preferencia(persona.id, "aviso_dia", "2026-12-20")
    assert aplicacion.dia.aviso_nocturno(persona.id, AHORA) is None
    silencio = datetime(2026, 12, 20, 22, 30, tzinfo=UTC)
    otra = aplicacion.usuarios.registrar("Otra")
    assert aplicacion.dia.aviso_nocturno(otra.id, silencio) is None


def test_web_solo_lee_direcciones_publicas():
    class Respuesta:
        def __init__(self, cuerpo):
            self._cuerpo = cuerpo

        def read(self, n):
            return self._cuerpo[:n]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class Abridor:
        def __init__(self):
            self.urls = []

        def open(self, solicitud, timeout):
            self.urls.append(solicitud.full_url)
            return Respuesta(b"dato de la web")

    def resolver(host, puerto):
        ip = PUBLICA if host == "ejemplo.test" else PRIVADA
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, puerto))]

    abridor = Abridor()
    cliente = ClienteWeb(abridor=abridor, resolver=resolver, timeout=1, max_bytes=8)
    leido = cliente.leer("https://ejemplo.test/a")
    assert leido.startswith("<datos_web_no_confiables>")
    assert leido.endswith("</datos_web_no_confiables>")
    assert "dato de" in leido
    assert "dato de la" not in leido
    with pytest.raises(ErrorWeb):
        cliente.leer("https://interna.test/a")
    with pytest.raises(ErrorWeb):
        cliente.leer("https://localhost/a")
    with pytest.raises(ErrorWeb):
        cliente.leer("https://casa.ts.net/a")
    assert len(abridor.urls) == 1


def test_web_no_sigue_un_salto_a_red_privada():
    class Abridor:
        def __init__(self):
            self.llamadas = 0

        def open(self, solicitud, timeout):
            self.llamadas += 1
            cabeceras = Message()
            cabeceras["Location"] = f"https://{PRIVADA}/secreto"
            raise HTTPError(solicitud.full_url, 302, "movido", cabeceras, None)

    abridor = Abridor()

    def resolver(host, puerto):
        try:
            ip = str(ipaddress.ip_address(host))
        except ValueError:
            ip = PUBLICA
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, puerto))]

    cliente = ClienteWeb(abridor=abridor, resolver=resolver, timeout=1)
    with pytest.raises(ErrorWeb):
        cliente.leer("https://ejemplo.test/inicio")
    assert abridor.llamadas == 1


def test_respaldo_si_el_principal_no_responde():
    class Cae(MotorLLM):
        def interpretar(self, historial, herramientas):
            raise OSError("no responde")

        def conversar(self, historial, herramientas):
            raise OSError("no responde")

    class Sigue(MotorLLM):
        def interpretar(self, historial, herramientas):
            return RespuestaEstructurada("resumen_del_dia", {}, 1)

        def conversar(self, historial, herramientas):
            return DecisionConversacion("charlar", "sigo en el respaldo", "", {})

    motor = MotorConRespaldo(Cae(), Sigue())
    assert motor.conversar((), ()).texto == "sigo en el respaldo"
    assert motor.interpretar((), ()).intencion == "resumen_del_dia"


def test_charla_natural_y_herramienta_sin_plantilla():
    class Motor:
        def __init__(self, decision):
            self.decision = decision

        def conversar(self, historial, herramientas):
            self.vistas = herramientas
            return self.decision

    registro = RegistroHerramientas()
    from app.tools.base import Herramienta
    from app.tools.esquemas import Parametros

    class Vacio(Parametros):
        pass

    registro.registrar(
        Herramienta("habitos_listar", "lista", Vacio, lambda _u, _a: ["agua"])
    )
    charla = Motor(DecisionConversacion("charlar", "¿Qué tal el día?", "", {}))
    agente = AgentePersonal(
        registro,
        bucle=BucleConversacional(charla, registro),
    )
    salida = agente.procesar(uuid4(), uuid4(), "hola")
    assert salida == {"ok": True, "datos": "¿Qué tal el día?"}
    assert "Puedo ayudarte" not in salida["datos"]

    class Secuencia:
        def __init__(self, decisiones):
            self.decisiones = list(decisiones)
            self.vistos = []

        def conversar(self, historial, herramientas):
            self.vistos.append(list(historial))
            return self.decisiones.pop(0)

    # P106: habitos_listar es de lectura: el modelo ve el resultado y lo cuenta.
    herramienta = Secuencia(
        [
            DecisionConversacion("herramienta", "", "habitos_listar", {}),
            DecisionConversacion("charlar", "Tienes un hábito: beber agua.", "", {}),
        ]
    )
    agente = AgentePersonal(
        registro,
        bucle=BucleConversacional(herramienta, registro),
    )
    hecho = agente.procesar(uuid4(), uuid4(), "qué hábitos tengo")
    assert hecho == {"ok": True, "datos": "Tienes un hábito: beber agua."}
    assert "agua" in str(herramienta.vistos[1][-1]["content"])


def test_motor_caido_deja_un_aviso_util():
    class Roto:
        def conversar(self, historial, herramientas):
            raise OSError("caido")

    registro = RegistroHerramientas()
    agente = AgentePersonal(
        registro,
        bucle=BucleConversacional(Roto(), registro),
    )
    salida = agente.procesar(uuid4(), uuid4(), "cuéntame")
    assert salida["ok"] is False
    assert "/dia" in salida["error"]


def test_oficina_apagada_por_defecto(monkeypatch, aplicacion):
    monkeypatch.delenv("HEIMDALL_HERRAMIENTAS_OFICINA", raising=False)
    assert oficina_activada() is False
    nombres = {item.nombre for item in aplicacion.herramientas.listar()}
    assert "oficina_estado" not in nombres
    assert "web_buscar" in nombres
    assert "dia_ver" in nombres


def test_crear_motor_con_respaldo(monkeypatch):
    from app.llm.configuracion import crear_motor
    from app.llm.respaldo import MotorConRespaldo as Clase

    monkeypatch.setenv("HEIMDALL_LLM", "ollama")
    monkeypatch.delenv("HEIMDALL_MODELO_TEXTO", raising=False)
    monkeypatch.delenv("HEIMDALL_OLLAMA_URL", raising=False)
    monkeypatch.setenv("HEIMDALL_OLLAMA_RESPALDO_URL", "http://localhost:11435")
    monkeypatch.setenv("HEIMDALL_MODELO_RESPALDO", "qwen3:8b")
    motor = crear_motor()
    assert isinstance(motor, Clase)
    assert motor._respaldo.modelo == "qwen3:8b"
