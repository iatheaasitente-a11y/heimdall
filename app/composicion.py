"""Composición de servicios, repositorios SQLite, herramientas y agentes."""

import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from urllib.request import build_opener
from uuid import UUID

from app.agents.fabrica import crear_agente
from app.agents.router import Router
from app.domain.nba.fuente import FuenteNBA
from app.llm.interfaz import MotorLLM
from app.repositories.sqlite_conversaciones import (
    RepositorioConversacionesSQLite,
    RepositorioMensajesSQLite,
)
from app.repositories.sqlite_dia import RepositorioDiaSQLite
from app.repositories.sqlite_eventos import RepositorioEventosSQLite
from app.repositories.sqlite_habitos import (
    RepositorioHabitosSQLite,
    RepositorioRegistrosHabitoSQLite,
)
from app.repositories.sqlite_memorias import RepositorioMemoriasSQLite
from app.repositories.sqlite_objetivos import RepositorioObjetivosSQLite
from app.repositories.sqlite_recordatorios import RepositorioRecordatoriosSQLite
from app.repositories.sqlite_usuarios import RepositorioUsuariosSQLite
from app.services.agenda import ServicioAgenda
from app.services.atajos import Atajos
from app.services.conversaciones import ServicioConversaciones
from app.services.dia import ServicioDia
from app.services.habitos import ServicioHabitos
from app.services.memorias import ServicioMemorias
from app.services.objetivos import ServicioObjetivos
from app.services.recordatorios import ServicioRecordatorios
from app.services.usuarios import ServicioUsuarios
from app.tools.oficina_puente import leer_estado, oficina_activada
from app.tools.persona import herramienta_oficina, herramientas_persona
from app.tools.registro import RegistroHerramientas, registrar_herramientas
from app.tools.web_segura import ClienteWeb


@dataclass(frozen=True)
class Composicion:
    """Servicios e interfaces públicas de una aplicación compuesta."""

    usuarios: ServicioUsuarios
    conversaciones: ServicioConversaciones
    herramientas: RegistroHerramientas
    router: Router
    recordatorios: ServicioRecordatorios
    dia: ServicioDia
    memorias: ServicioMemorias
    agenda: ServicioAgenda | None = None
    habitos: ServicioHabitos | None = None
    objetivos: ServicioObjetivos | None = None
    repositorio_dia: RepositorioDiaSQLite | None = None


def crear_composicion(
    conexion: sqlite3.Connection,
    reloj: Callable[[], datetime],
    motor: MotorLLM | None = None,
    modo_llm: str | None = None,
    fuente_nba: FuenteNBA | None = None,
    oficina: bool | None = None,
) -> Composicion:
    """Compone la aplicación sobre una conexión y dependencias inyectadas.

    ``oficina=None`` respeta la bandera de entorno. ``True`` o ``False`` la
    fijan para esta conexión (un usuario no hereda la decisión de otro).
    """
    repositorio_usuarios = RepositorioUsuariosSQLite(conexion)
    repositorio_eventos = RepositorioEventosSQLite(conexion)
    repositorio_habitos = RepositorioHabitosSQLite(conexion)
    repositorio_registros = RepositorioRegistrosHabitoSQLite(conexion)
    repositorio_objetivos = RepositorioObjetivosSQLite(conexion)
    repositorio_recordatorios = RepositorioRecordatoriosSQLite(conexion)
    repositorio_conversaciones = RepositorioConversacionesSQLite(conexion)
    repositorio_mensajes = RepositorioMensajesSQLite(conexion)

    usuarios = ServicioUsuarios(repositorio_usuarios)
    agenda = ServicioAgenda(
        repositorio_usuarios,
        repositorio_eventos,
        repositorio_recordatorios,
    )
    habitos = ServicioHabitos(
        repositorio_usuarios,
        repositorio_habitos,
        repositorio_registros,
        reloj,
    )
    objetivos = ServicioObjetivos(
        repositorio_usuarios,
        repositorio_objetivos,
        reloj,
    )
    recordatorios = ServicioRecordatorios(
        repositorio_usuarios,
        repositorio_eventos,
        repositorio_recordatorios,
        reloj,
    )
    conversaciones = ServicioConversaciones(
        repositorio_usuarios,
        repositorio_conversaciones,
        repositorio_mensajes,
        reloj,
    )
    herramientas = registrar_herramientas(
        RegistroHerramientas(),
        usuarios,
        agenda,
        habitos,
        objetivos,
        recordatorios,
        fuente_nba,
    )

    def ahora_por_usuario(usuario_id: UUID) -> datetime:
        usuario = usuarios.obtener(usuario_id)
        return reloj().astimezone(usuario.zona())

    def hoy_por_usuario(usuario_id: UUID) -> date:
        return ahora_por_usuario(usuario_id).date()

    repositorio_dia = RepositorioDiaSQLite(conexion)
    dia = ServicioDia(usuarios, repositorio_dia)
    memorias = ServicioMemorias(
        usuarios,
        RepositorioMemoriasSQLite(conexion),
        reloj,
    )
    for herramienta in herramientas_persona(
        dia,
        memorias,
        ClienteWeb.desde_entorno(),
        hoy_por_usuario,
        ahora_por_usuario,
        habitos,
    ):
        herramientas.registrar(herramienta)
    if oficina_activada() if oficina is None else oficina:
        url_oficina = os.getenv("HEIMDALL_OFICINA_ESTADO_URL", "")
        herramientas.registrar(
            herramienta_oficina(lambda: leer_estado(url_oficina, build_opener()))
        )
    atajos = Atajos(dia, habitos, memorias, hoy_por_usuario, ahora_por_usuario)

    def contexto_turno(usuario_id: UUID) -> str:
        momento = ahora_por_usuario(usuario_id)
        zona = getattr(momento.tzinfo, "key", "") or ""
        nucleo = memorias.nucleo(usuario_id)
        marca = momento.strftime("%Y-%m-%d %H:%M")
        lineas = [f"Fecha y hora local: {marca} {zona}".rstrip()]
        if nucleo:
            lineas.append("Memoria núcleo:\n" + nucleo)
        return "\n".join(lineas)

    agente = crear_agente(
        "personal",
        herramientas,
        hoy_por_usuario,
        motor=motor,
        modo_llm=modo_llm,
        ahora_por_usuario=ahora_por_usuario,
        atajos=atajos,
        contexto=contexto_turno,
    )
    return Composicion(
        usuarios,
        conversaciones,
        herramientas,
        Router(agente),
        recordatorios,
        dia,
        memorias,
        agenda,
        habitos,
        objetivos,
        repositorio_dia,
    )
