"""Herramientas de día, memoria, web y, si la bandera está, oficina."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.services.dia import ServicioDia, texto_dia
from app.services.habitos import ServicioHabitos
from app.services.informe import texto_semana
from app.services.memorias import ServicioMemorias
from app.tools.base import Herramienta
from app.tools.esquemas import Parametros
from app.tools.web_segura import ClienteWeb, ErrorWeb


class VerDia(Parametros):
    """Fecha opcional en formato AAAA-MM-DD."""

    fecha: str | None = Field(default=None, max_length=10)


class AnotarBloque(Parametros):
    """Celda de una hora. No se guarda si falta la confirmación."""

    fecha: str = Field(max_length=10)
    hora: int = Field(ge=0, le=23)
    actividad: str = Field(min_length=1, max_length=200)
    categoria: str = Field(default="", max_length=80)
    animo: int | None = Field(default=None, ge=1, le=5)
    energia: int | None = Field(default=None, ge=1, le=5)
    nota: str = Field(default="", max_length=500)
    origen: str = Field(default="texto", max_length=10)
    confirmar: bool = False


class GuardarMemoria(Parametros):
    """Hecho de una capa. No se guarda si falta la confirmación."""

    capa: str = Field(max_length=20)
    texto: str = Field(min_length=1, max_length=1000)
    confirmar: bool = False


class BuscarMemoria(Parametros):
    """Palabras para el índice de memoria."""

    consulta: str = Field(min_length=1, max_length=200)


class OlvidarMemoria(Parametros):
    """Borrado de una memoria propia. Exige confirmación."""

    memoria_id: int = Field(ge=1)
    confirmar: bool = False


class BuscarWeb(Parametros):
    """Consulta o URL pública de solo lectura."""

    consulta: str = Field(min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=300)


class EstadoOficina(Parametros):
    """Sin argumentos: el puente no recibe datos de la persona."""


class HoraActual(Parametros):
    """Sin argumentos: la hora es la de la zona de la persona."""


class ResumenSemanal(Parametros):
    """Sin argumentos: solo los últimos siete días de esta persona."""


def herramientas_persona(
    dia: ServicioDia,
    memorias: ServicioMemorias,
    web: ClienteWeb,
    hoy,
    ahora,
    habitos: ServicioHabitos,
) -> list[Herramienta]:
    """Crea las herramientas personales nuevas."""

    def ver_dia(usuario_id, args):
        fecha = args["fecha"] or hoy(usuario_id).isoformat()
        return texto_dia(dia.ver(usuario_id, fecha))

    def anotar(usuario_id, args):
        return dia.anotar(usuario_id, **args)

    def guardar(usuario_id, args):
        return memorias.guardar(usuario_id, **args)

    def buscar_memoria(usuario_id, args):
        return memorias.buscar(usuario_id, args["consulta"])

    def olvidar(usuario_id, args):
        return memorias.olvidar(usuario_id, args["memoria_id"], args["confirmar"])

    def buscar_web(_usuario_id, args):
        try:
            return web.buscar(args["consulta"], args["url"])
        except ErrorWeb as error:
            raise ValueError(str(error)) from error

    def hora_actual(usuario_id: UUID, _args):
        momento: datetime = ahora(usuario_id)
        zona = getattr(momento.tzinfo, "key", "") or ""
        marca = momento.strftime("%Y-%m-%d %H:%M")
        return f"{marca} {zona}".strip()

    def resumen(usuario_id: UUID, _args):
        return texto_semana(dia, habitos, usuario_id, ahora(usuario_id))

    return [
        Herramienta(
            "dia_ver",
            "Muestra el día en 24 horas y los huecos.",
            VerDia,
            ver_dia,
        ),
        Herramienta(
            "dia_anotar",
            "Anota una hora del día. Pide confirmación antes de guardar.",
            AnotarBloque,
            anotar,
        ),
        Herramienta(
            "memoria_guardar",
            "Guarda un hecho en la memoria por capas, tras confirmación.",
            GuardarMemoria,
            guardar,
        ),
        Herramienta(
            "memoria_buscar",
            "Busca en la memoria de esta persona.",
            BuscarMemoria,
            buscar_memoria,
        ),
        Herramienta(
            "memoria_olvidar",
            "Borra una memoria propia, tras confirmación.",
            OlvidarMemoria,
            olvidar,
        ),
        Herramienta(
            "web_buscar",
            "Lee una página pública. Solo lectura, sin datos privados.",
            BuscarWeb,
            buscar_web,
        ),
        Herramienta(
            "hora_actual",
            "Fecha y hora local exactas en la zona de esta persona.",
            HoraActual,
            hora_actual,
        ),
        Herramienta(
            "resumen_semanal",
            "Resume los últimos 7 días de hábitos y de bloques de 24 horas.",
            ResumenSemanal,
            resumen,
        ),
    ]


def herramienta_oficina(lector) -> Herramienta:
    """Herramienta de oficina. Solo se registra con la bandera encendida."""

    def estado(_usuario_id, _args):
        try:
            return lector()
        except ErrorWeb as error:
            raise ValueError(str(error)) from error

    return Herramienta(
        "oficina_estado",
        "Lee un estado ya configurado de la oficina. No envía datos personales.",
        EstadoOficina,
        estado,
    )


