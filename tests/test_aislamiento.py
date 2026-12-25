"""Cada chat lee y escribe solo su SQLite. El rol de oficina sale de un fichero local."""

import json
import sqlite3
from datetime import UTC, datetime

from app.aislamiento import (
    ErrorAislamiento,
    id_aislado,
    oficina_permitida,
    raiz_datos,
    ruta_base,
)
from app.bot_telegram import ejecutar_unificado
from app.enrutador import EnrutadorUsuarios
from app.telegram.configuracion import ConfiguracionTelegram

AHORA = datetime(2026, 12, 25, 9, tzinfo=UTC)
ALFA = "1001"
BETA = "1002"
FRASE_ALFA = "alfa-manzana-unica"
FRASE_BETA = "beta-pera-unica"


def _entorno(raiz, pruebas, rbac=""):
    return {
        "HEIMDALL_DATOS": str(raiz),
        "HEIMDALL_DATOS_PRUEBAS": str(pruebas),
        "HEIMDALL_ENTORNO": "",
        "HEIMDALL_RBAC": rbac,
        "HEIMDALL_HERRAMIENTAS_OFICINA": "0",
    }


def _frase_en(ruta, frase):
    conexion = sqlite3.connect(f"file:{ruta.resolve().as_uri().removeprefix('file:')}?mode=ro", uri=True)
    try:
        filas = conexion.execute("SELECT contenido FROM mensajes").fetchall()
    finally:
        conexion.close()
    return any(frase in (fila[0] or "") for fila in filas)


class _Transporte:
    def __init__(self, actualizaciones):
        self.actualizaciones = list(actualizaciones)
        self.enviados = []

    def __call__(self, solicitud, timeout):
        import json as _json

        metodo = solicitud.full_url.rsplit("/", 1)[-1]
        cuerpo = _json.loads(solicitud.data.decode("utf-8"))
        if metodo == "getUpdates":
            resultado, self.actualizaciones = self.actualizaciones, []
            return _json.dumps({"ok": True, "result": resultado}).encode()
        self.enviados.append((metodo, cuerpo))
        return b'{"ok": true, "result": {}}'


def _aviso(chat, texto, update_id):
    return {
        "update_id": update_id,
        "message": {
            "chat": {"id": int(chat), "type": "private"},
            "text": texto,
        },
    }


def test_dos_usuarios_no_comparten_frases(tmp_path, monkeypatch):
    monkeypatch.delenv("HEIMDALL_METRICAS_RUTA", raising=False)
    raiz = tmp_path / "prod"
    pruebas = tmp_path / "pruebas"
    entorno = _entorno(raiz, pruebas)
    enrutador = EnrutadorUsuarios(entorno, {})
    enrutador.anotar(ALFA, FRASE_ALFA)
    enrutador.anotar(BETA, FRASE_BETA)

    ruta_alfa = enrutador.ruta(ALFA)
    ruta_beta = enrutador.ruta(BETA)
    assert ruta_alfa != ruta_beta
    assert ruta_alfa.parent.name == id_aislado(ALFA)
    assert ALFA not in str(ruta_alfa)
    assert BETA not in str(ruta_beta)
    assert FRASE_ALFA in enrutador.textos(ALFA)
    assert FRASE_BETA not in enrutador.textos(ALFA)
    assert FRASE_BETA in enrutador.textos(BETA)
    assert FRASE_ALFA not in enrutador.textos(BETA)
    assert FRASE_ALFA.encode() not in ruta_beta.read_bytes()
    assert FRASE_BETA.encode() not in ruta_alfa.read_bytes()


def test_el_bucle_escribe_cada_aviso_en_su_base(tmp_path, monkeypatch):
    monkeypatch.delenv("HEIMDALL_METRICAS_RUTA", raising=False)
    raiz = tmp_path / "prod"
    pruebas = tmp_path / "pruebas"
    entorno = _entorno(raiz, pruebas)
    enrutador = EnrutadorUsuarios(entorno, {})
    config = ConfiguracionTelegram("credencial-prueba", frozenset({ALFA, BETA}))
    transporte = _Transporte(
        [
            _aviso(ALFA, FRASE_ALFA, 1),
            _aviso(BETA, FRASE_BETA, 2),
            _aviso("1003", "intruso-no-entra", 3),
        ]
    )

    ejecutar_unificado(
        config,
        enrutador,
        reloj=lambda: AHORA,
        vueltas=1,
        transporte=transporte,
        pausar=lambda _s: None,
        espera=1,
    )

    assert _frase_en(enrutador.ruta(ALFA), FRASE_ALFA)
    assert not _frase_en(enrutador.ruta(ALFA), FRASE_BETA)
    assert _frase_en(enrutador.ruta(BETA), FRASE_BETA)
    assert not _frase_en(enrutador.ruta(BETA), FRASE_ALFA)
    intruso = id_aislado("1003")
    assert not (raiz / "usuarios" / intruso).exists()
    poller = (raiz / "poller.sqlite").read_bytes()
    assert FRASE_ALFA.encode() not in poller
    assert FRASE_BETA.encode() not in poller


def test_pruebas_no_toca_la_raiz_de_produccion(tmp_path):
    raiz = tmp_path / "prod"
    pruebas = tmp_path / "pruebas"
    entorno = _entorno(raiz, pruebas)
    entorno["HEIMDALL_ENTORNO"] = "pruebas"
    destino = ruta_base(ALFA, entorno)
    assert pruebas in destino.parents
    assert raiz not in destino.parents
    EnrutadorUsuarios(entorno, {}).anotar(ALFA, "solo-pruebas")
    assert destino.is_file()
    assert not (raiz / "usuarios").exists()


def test_pruebas_rechaza_la_misma_raiz_que_produccion(tmp_path):
    raiz = tmp_path / "prod"
    entorno = _entorno(raiz, raiz)
    entorno["HEIMDALL_ENTORNO"] = "pruebas"
    try:
        raiz_datos(entorno)
    except ErrorAislamiento:
        return
    raise AssertionError("debía negar la raíz de pruebas")


def test_rbac_personal_no_entra_en_oficina_aunque_la_bandera_este(tmp_path):
    raiz = tmp_path / "prod"
    pruebas = tmp_path / "pruebas"
    ficha = tmp_path / "rbac.json"
    ficha.write_text(
        json.dumps({"roles": {ALFA: "admin_oficina", BETA: "personal", "1009": "rey"}}),
        encoding="utf-8",
    )
    entorno = _entorno(raiz, pruebas, str(ficha))
    entorno["HEIMDALL_HERRAMIENTAS_OFICINA"] = "1"
    enrutador = EnrutadorUsuarios.desde_entorno(entorno)
    assert "oficina_estado" in enrutador.nombres_herramientas(ALFA)
    assert "oficina_estado" not in enrutador.nombres_herramientas(BETA)
    assert "oficina_estado" not in enrutador.nombres_herramientas("1009")
    entorno["HEIMDALL_HERRAMIENTAS_OFICINA"] = "0"
    apagado = EnrutadorUsuarios.desde_entorno(entorno)
    assert "oficina_estado" not in apagado.nombres_herramientas(ALFA)
    assert oficina_permitida(BETA, enrutador.roles, bandera=True) is False


def test_rbac_ausente_deja_a_todos_en_personal(tmp_path):
    entorno = _entorno(tmp_path / "prod", tmp_path / "pruebas", str(tmp_path / "no-esta.json"))
    entorno["HEIMDALL_HERRAMIENTAS_OFICINA"] = "1"
    enrutador = EnrutadorUsuarios.desde_entorno(entorno)
    assert enrutador.permite_oficina(ALFA) is False


def test_id_con_ruta_no_crea_carpeta(tmp_path):
    entorno = _entorno(tmp_path / "prod", tmp_path / "pruebas")
    try:
        ruta_base("../" + ALFA, entorno)
    except ErrorAislamiento:
        return
    raise AssertionError("debía rechazar el identificador")
