"""Textos de la semana y de la exportación. Solo datos de una persona."""

from datetime import datetime, timedelta
from uuid import UUID

from app.services.dia import ServicioDia
from app.services.habitos import ServicioHabitos
from app.services.memorias import ServicioMemorias


def texto_semana(
    dia: ServicioDia,
    habitos: ServicioHabitos,
    usuario_id: UUID,
    ahora: datetime,
) -> str:
    """Cubre los últimos siete días y los hábitos activos de esa persona."""
    hoy = ahora.date()
    desde = hoy - timedelta(days=6)
    lineas = ["Resumen de los últimos 7 días."]
    for desplazamiento in range(6, -1, -1):
        fecha = (hoy - timedelta(days=desplazamiento)).isoformat()
        vista = dia.ver(usuario_id, fecha)
        huecos = vista.get("huecos")
        libres = len(huecos) if isinstance(huecos, list) else 24
        anotadas = 24 - libres
        lineas.append(f"{fecha}: {_horas(anotadas)}, {_huecos(libres)}.")
    activos = habitos.listar_habitos(usuario_id, solo_activos=True)
    if not activos:
        lineas.append("Hábitos activos: ninguno.")
        return "\n".join(lineas)
    lineas.append("Hábitos activos:")
    zona = ahora.tzinfo
    for habito in activos:
        cuenta = 0
        for registro in habitos.listar_registros(usuario_id, habito.id):
            momento = registro.fecha
            if zona is not None:
                momento = momento.astimezone(zona)
            if desde <= momento.date() <= hoy:
                cuenta += 1
        lineas.append(f"- {habito.nombre}: {cuenta} en 7 días")
    return "\n".join(lineas)


def texto_exportacion(
    dia: ServicioDia,
    habitos: ServicioHabitos,
    memorias: ServicioMemorias,
    usuario_id: UUID,
    ahora: datetime,
) -> str:
    """Markdown con hábitos, bloques recientes y memorias de esa persona."""
    hoy = ahora.date()
    partes = ["# Exportación", "", "## Hábitos"]
    activos = habitos.listar_habitos(usuario_id, solo_activos=True)
    if not activos:
        partes.append("Ninguno.")
    else:
        partes.extend(f"- {habito.nombre}" for habito in activos)
    partes.extend(["", "## Bloques recientes"])
    bloques = 0
    for desplazamiento in range(6, -1, -1):
        fecha = (hoy - timedelta(days=desplazamiento)).isoformat()
        vista = dia.ver(usuario_id, fecha)
        horas = vista.get("horas")
        if not isinstance(horas, list):
            continue
        for celda in horas:
            actividad = celda.get("actividad")
            if not actividad:
                continue
            bloques += 1
            partes.append(f"- {fecha} {int(celda['hora']):02d} {actividad}")
    if bloques == 0:
        partes.append("Ninguno.")
    partes.extend(["", "## Memorias"])
    hechos = memorias.listar(usuario_id)
    if not hechos:
        partes.append("Ninguna.")
    else:
        partes.extend(f"- ({fila['capa']}) {fila['texto']}" for fila in hechos)
    return "\n".join(partes)


def _horas(cantidad: int) -> str:
    if cantidad == 1:
        return "1 hora anotada"
    return f"{cantidad} horas anotadas"


def _huecos(cantidad: int) -> str:
    if cantidad == 1:
        return "1 hueco"
    return f"{cantidad} huecos"
