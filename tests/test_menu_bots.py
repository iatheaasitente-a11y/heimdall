"""Menú, check-ins y métricas privadas. Sin modelo y sin datos de chat en el JSON."""

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.database.esquema import aplicar_schema
from app.repositories.sqlite_conversaciones import (
    RepositorioConversacionesSQLite,
    RepositorioMensajesSQLite,
)
from app.repositories.sqlite_dia import RepositorioDiaSQLite
from app.repositories.sqlite_usuarios import RepositorioUsuariosSQLite
from app.services.checkins import Checkins
from app.services.conversaciones import ServicioConversaciones
from app.services.metricas_privadas import EmisorMetricas
from app.services.usuarios import ServicioUsuarios
from app.telegram.conector import ConectorTelegram
from app.telegram.configuracion import ConfiguracionTelegram
from app.telegram.menu import callback_valido, teclado_menu

MADRID = ZoneInfo("Europe/Madrid")


class _Transporte:
    def __init__(self):
        self.cuerpos = []

    def __call__(self, solicitud, timeout):
        self.cuerpos.append(json.loads(solicitud.data.decode()))
        return b'{"ok":true,"result":[]}'


class _Router:
    def __init__(self):
        self.llamadas = 0

    def procesar(self, *args, **kwargs):
        self.llamadas += 1
        return {"mensaje": "no deberías verme"}


def _entorno():
    conexion = sqlite3.connect(":memory:")
    conexion.row_factory = sqlite3.Row
    aplicar_schema(conexion)
    usuarios = ServicioUsuarios(RepositorioUsuariosSQLite(conexion))
    usuario = usuarios.registrar("Cuenta de prueba")
    return conexion, usuarios, usuario


def _conector(conexion, usuarios, usuario, transporte, **extra):
    conversaciones = ServicioConversaciones(
        RepositorioUsuariosSQLite(conexion),
        RepositorioConversacionesSQLite(conexion),
        RepositorioMensajesSQLite(conexion),
    )
    return ConectorTelegram(
        ConfiguracionTelegram("credencial-prueba", frozenset({"123"})),
        {"123": usuario.id},
        usuarios,
        conversaciones,
        extra.pop("router", _Router()),
        confirmar=conexion.commit,
        revertir=conexion.rollback,
        pausar_error=lambda: None,
        transporte=transporte,
        **extra,
    )


class TestMenu(unittest.TestCase):
    def test_el_callback_solo_acepta_prefijos_cortos(self):
        self.assertTrue(callback_valido("menu:hoy"))
        self.assertTrue(callback_valido("hab:" + "ab" * 16))
        self.assertTrue(callback_valido("chk:a:3"))
        self.assertFalse(callback_valido("../etc/passwd"))
        self.assertFalse(callback_valido("menu:" + "a" * 80))
        self.assertFalse(callback_valido("chat:hola"))
        botones = [b["callback_data"] for fila in teclado_menu()["inline_keyboard"] for b in fila]
        self.assertEqual(
            botones,
            ["menu:hoy", "menu:semana", "menu:habitos", "menu:objetivos", "menu:ajustes"],
        )

    def test_menu_no_entra_en_el_modelo_y_el_boton_se_contesta(self):
        conexion, usuarios, usuario = _entorno()
        transporte = _Transporte()
        router = _Router()
        conector = _conector(
            conexion,
            usuarios,
            usuario,
            transporte,
            router=router,
            repositorio_dia=RepositorioDiaSQLite(conexion),
            reloj=lambda: datetime(2026, 12, 22, 8, 5, tzinfo=MADRID),
        )
        conector.procesar_actualizacion(
            {"message": {"chat": {"id": 123, "type": "private"}, "text": "/menu"}},
            15,
        )
        self.assertEqual(router.llamadas, 0)
        self.assertTrue(transporte.cuerpos[0]["reply_markup"]["inline_keyboard"])
        self.assertNotIn("Nube", transporte.cuerpos[0]["text"])
        transporte.cuerpos.clear()
        conector.procesar_actualizacion(
            {
                "callback_query": {
                    "id": "cb-1",
                    "data": "menu:ajustes",
                    "message": {"chat": {"id": 123, "type": "private"}},
                }
            },
            15,
        )
        self.assertEqual(transporte.cuerpos[0]["callback_query_id"], "cb-1")
        self.assertIn("Ajustes", transporte.cuerpos[1]["text"])
        self.assertEqual(router.llamadas, 0)
        conector.obtener_actualizaciones(10, 15)
        pedido = transporte.cuerpos[-1]
        self.assertEqual(pedido["allowed_updates"], ["message", "callback_query"])


class TestCheckins(unittest.TestCase):
    def test_manana_no_pisa_el_sueno_ni_se_repite(self):
        conexion, usuarios, usuario = _entorno()
        dias = RepositorioDiaSQLite(conexion)
        fecha = "2026-12-22"
        dias.actualizar_resumen(usuario.id, fecha, "", "", 7.5, None, None)
        checkins = Checkins(usuarios, dias)
        ahora = datetime(2026, 12, 22, 8, 5, tzinfo=MADRID)
        aviso = checkins.aviso_si_toca(usuario, ahora)
        self.assertTrue(aviso[0].startswith("¿Cómo amaneces?"))
        self.assertIsNone(checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora))
        texto, _teclado = checkins.boton(usuario, "chk:a:4", ahora)
        self.assertIn("energía", texto)
        texto, _teclado = checkins.boton(usuario, "chk:e:2", ahora)
        self.assertTrue(texto.startswith("Anotado"))
        fila = dias.obtener_dia(usuario.id, fecha)
        self.assertEqual((fila["animo"], fila["energia"], fila["sueno_horas"]), (4, 2, 7.5))
        self.assertIsNone(checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora))

    def test_noche_guarda_frases_una_sola_vez(self):
        conexion, usuarios, usuario = _entorno()
        dias = RepositorioDiaSQLite(conexion)
        checkins = Checkins(usuarios, dias)
        ahora = datetime(2026, 12, 22, 21, 10, tzinfo=MADRID)
        usuarios.cambiar_preferencia(usuario.id, "checkin_manana_fecha", "2026-12-22")
        aviso = checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora)
        self.assertTrue(aviso[0].startswith("¿Cómo fue el día?"))
        self.assertTrue(checkins.texto(usuario, "Un día tranquilo", ahora).startswith("¿Qué te llevas"))
        self.assertEqual(
            checkins.texto(usuario, "Aprendí a probar", ahora),
            "Queda anotado. Buenas noches.",
        )
        fila = dias.obtener_dia(usuario.id, "2026-12-22")
        self.assertEqual(fila["resumen"], "Un día tranquilo")
        self.assertEqual(fila["reflexion"], "Aprendí a probar")
        self.assertIsNone(checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora))

    def test_una_orden_cierra_el_checkin_y_no_se_traga(self):
        """Revisión P84 (Claude): tras la pregunta de la noche, /menu u otra orden siguen su camino."""
        conexion, usuarios, usuario = _entorno()
        dias = RepositorioDiaSQLite(conexion)
        checkins = Checkins(usuarios, dias)
        ahora = datetime(2026, 12, 22, 21, 10, tzinfo=MADRID)
        usuarios.cambiar_preferencia(usuario.id, "checkin_manana_fecha", "2026-12-22")
        checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora)
        self.assertIsNone(checkins.texto(usuario, "/menu", ahora))
        self.assertEqual(usuarios.obtener(usuario.id).preferencias["checkin_espera"], "")
        self.assertIsNone(checkins.texto(usuario, "¿qué tengo mañana?", ahora))   # ya no se guarda como resumen
        self.assertIsNone(dias.obtener_dia(usuario.id, "2026-12-22"))

    def test_saltar_cierra_el_checkin_sin_anotar(self):
        conexion, usuarios, usuario = _entorno()
        dias = RepositorioDiaSQLite(conexion)
        checkins = Checkins(usuarios, dias)
        ahora = datetime(2026, 12, 22, 21, 10, tzinfo=MADRID)
        usuarios.cambiar_preferencia(usuario.id, "checkin_manana_fecha", "2026-12-22")
        aviso = checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora)
        self.assertIn("saltar", aviso[0])
        self.assertEqual(checkins.texto(usuario, "Saltar", ahora), "Vale, lo dejamos para otro día.")
        self.assertIsNone(dias.obtener_dia(usuario.id, "2026-12-22"))
        self.assertIsNone(checkins.aviso_si_toca(usuarios.obtener(usuario.id), ahora))   # no se repite hoy

    def test_menu_por_el_conector_cierra_el_checkin(self):
        """2.ª revisión de Grok: /menu llega por el conector y también cierra la pregunta."""
        conexion, usuarios, usuario = _entorno()
        usuarios.cambiar_preferencia(usuario.id, "checkin_espera", "resumen")
        transporte = _Transporte()
        conector = _conector(
            conexion, usuarios, usuario, transporte,
            repositorio_dia=RepositorioDiaSQLite(conexion),
            reloj=lambda: datetime(2026, 12, 22, 21, 30, tzinfo=MADRID),
        )
        conector.procesar_actualizacion(
            {"message": {"chat": {"id": 123, "type": "private"}, "text": "/menu"}}, 15
        )
        self.assertTrue(transporte.cuerpos[0]["reply_markup"]["inline_keyboard"])
        self.assertEqual(usuarios.obtener(usuario.id).preferencias["checkin_espera"], "")

    def test_saltar_en_la_reflexion_guarda_el_resumen(self):
        conexion, usuarios, usuario = _entorno()
        dias = RepositorioDiaSQLite(conexion)
        checkins = Checkins(usuarios, dias)
        ahora = datetime(2026, 12, 22, 21, 10, tzinfo=MADRID)
        usuarios.cambiar_preferencia(usuario.id, "checkin_espera", "resumen")
        checkins.texto(usuario, "Un día largo", ahora)
        self.assertEqual(checkins.texto(usuario, "¿Luego?", ahora), "Vale, lo dejamos para otro día.")
        fila = dias.obtener_dia(usuario.id, "2026-12-22")
        self.assertEqual(fila["resumen"], "Un día largo")
        self.assertIn(fila["reflexion"], ("", None))

    def test_no_es_una_respuesta_y_saltar_vale_de_nombre(self):
        conexion, usuarios, usuario = _entorno()
        dias = RepositorioDiaSQLite(conexion)
        checkins = Checkins(usuarios, dias)
        ahora = datetime(2026, 12, 22, 21, 10, tzinfo=MADRID)
        usuarios.cambiar_preferencia(usuario.id, "checkin_espera", "resumen")
        self.assertTrue(checkins.texto(usuario, "no,", ahora).startswith("¿Qué te llevas"))
        usuarios.cambiar_preferencia(usuario.id, "checkin_espera", "nombre")
        self.assertEqual(checkins.texto(usuario, "Luego", ahora), "A partir de ahora me llamo Luego.")

    def test_hermes_no_se_presenta_como_heimdall(self):
        from unittest import mock

        from app.services.preferencias import nombre_bot

        with mock.patch.dict("os.environ", {"HEIMDALL_ASISTENTE": "hermes"}):
            self.assertEqual(nombre_bot({}), "Hermes")
            self.assertEqual(nombre_bot({"nombre_bot": "Nube"}), "Nube")
        with mock.patch.dict("os.environ", {"HEIMDALL_ASISTENTE": ""}):
            self.assertEqual(nombre_bot({}), "Heimdall")

    def test_el_nombre_del_bot_cabe_en_una_linea(self):
        conexion, usuarios, usuario = _entorno()
        checkins = Checkins(usuarios, RepositorioDiaSQLite(conexion))
        usuarios.cambiar_preferencia(usuario.id, "checkin_espera", "nombre")
        ahora = datetime(2026, 12, 22, 12, tzinfo=MADRID)
        self.assertIn("32", checkins.texto(usuario, "una\nlinea", ahora))
        self.assertEqual(checkins.texto(usuario, "Nube", ahora), "A partir de ahora me llamo Nube.")
        self.assertEqual(usuarios.obtener(usuario.id).preferencias["nombre_bot"], "Nube")


class TestMetricas(unittest.TestCase):
    def test_emisor_solo_escribe_contadores_y_espera_un_minuto(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "heimdall" / "metricas-bot.json"
            emisor = EmisorMetricas(str(ruta))
            emisor.anotar("ollama_timeout")
            emisor.anotar("tool_errors", "agenda")
            emisor.anotar("tool_errors", "Chat secreto")
            emisor.anotar("degraded_reply")
            emisor.anotar_latencia(True)
            emisor.anotar_latencia(100)
            emisor.anotar_latencia(400)
            self.assertTrue(emisor.escribir_si_toca(1_700_000_000))
            self.assertFalse(emisor.escribir_si_toca(1_700_000_010))
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        self.assertEqual(
            set(datos),
            {
                "degraded_reply",
                "sin_sintesis",
                "ollama_timeout",
                "fallback_win1",
                "tool_errors",
                "latencia_p95_ms",
                "updated_at",
            },
        )
        self.assertEqual(datos["tool_errors"], {"agenda": 1})
        self.assertEqual(datos["ollama_timeout"], 1)
        self.assertNotIn("secreto", json.dumps(datos))
        self.assertFalse(EmisorMetricas("").escribir_si_toca(1))

    def test_el_conector_cuenta_un_timeout_sin_volcar_el_texto(self):
        conexion, usuarios, usuario = _entorno()
        emisor = EmisorMetricas("")
        conector = _conector(conexion, usuarios, usuario, _Transporte(), metricas=emisor)
        conector._registrar_error("consulta", TimeoutError("texto que no debe copiarse"))
        self.assertEqual(emisor.ollama_timeout, 1)
        self.assertEqual(emisor.tool_errors, {})
        conector._registrar_error("actualización", OSError("x"))
        self.assertEqual(emisor.tool_errors, {"actualizacion": 1})


if __name__ == "__main__":
    unittest.main()
