"""Una base distinta por usuario y un rol leído fuera del repo.

La ruta es ``<raíz>/usuarios/<id_aislado>/bot.db``. ``id_aislado`` es el
SHA-256 del identificador de Telegram, así el número no queda en el árbol
de ficheros. ``HEIMDALL_ENTORNO=pruebas`` usa otra raíz y se niega a abrir
la de producción.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path

ROL_ADMIN = "admin_oficina"
ROL_PERSONAL = "personal"
_ROLES = frozenset({ROL_ADMIN, ROL_PERSONAL})


class ErrorAislamiento(ValueError):
    """La ruta o el entorno no se pueden usar sin mezclar datos."""


def id_aislado(telegram_id: str) -> str:
    """Identificador de carpeta. No es el número de Telegram."""
    texto = str(telegram_id).strip()
    if not texto.isdigit() or texto != str(int(texto)) or int(texto) <= 0:
        raise ErrorAislamiento("el identificador de Telegram no es válido")
    if len(texto) > 20:
        raise ErrorAislamiento("el identificador de Telegram no es válido")
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _resolver(ruta: str) -> Path:
    return Path(ruta).expanduser().resolve()


def _se_pisan(una: Path, otra: Path) -> bool:
    return una == otra or una in otra.parents or otra in una.parents


def raiz_datos(entorno: Mapping[str, str] | None = None) -> Path:
    """Raíz de las bases. En pruebas nunca es la de producción."""
    valores = os.environ if entorno is None else entorno
    modo = valores.get("HEIMDALL_ENTORNO", "").strip().casefold()
    produccion = _resolver(valores.get("HEIMDALL_DATOS", "").strip() or "/datos")
    if modo == "pruebas":
        texto = valores.get("HEIMDALL_DATOS_PRUEBAS", "").strip()
        if not texto:
            raise ErrorAislamiento(
                "HEIMDALL_ENTORNO=pruebas exige HEIMDALL_DATOS_PRUEBAS"
            )
        raiz = _resolver(texto)
        if _se_pisan(raiz, produccion):
            raise ErrorAislamiento(
                "la raíz de pruebas no puede coincidir con la de producción"
            )
        return raiz
    if modo not in ("", "produccion", "producción"):
        raise ErrorAislamiento("HEIMDALL_ENTORNO no reconocido")
    return produccion


def ruta_base(telegram_id: str, entorno: Mapping[str, str] | None = None) -> Path:
    """Ruta de la SQLite de un usuario, dentro de su carpeta y de ninguna más."""
    aislado = id_aislado(telegram_id)
    if len(aislado) != 64 or any(caracter not in "0123456789abcdef" for caracter in aislado):
        raise ErrorAislamiento("id aislado inseguro")
    raiz = raiz_datos(entorno)
    destino = (raiz / "usuarios" / aislado / "bot.db").resolve()
    if destino.parent.parent.parent != raiz:
        raise ErrorAislamiento("la ruta sale de la raíz de datos")
    return destino


def cargar_roles(ruta: str | Path | None) -> dict[str, str]:
    """Lee el RBAC local. Si falta o está mal, nadie es admin (fallo cerrado)."""
    if ruta is None or str(ruta).strip() == "":
        return {}
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    crudo = datos.get("roles") if isinstance(datos, dict) else None
    if not isinstance(crudo, dict):
        return {}
    roles: dict[str, str] = {}
    for clave, valor in crudo.items():
        try:
            canonico = str(int(str(clave).strip()))
        except (TypeError, ValueError):
            continue
        if canonico == "0" or str(clave).strip() != canonico:
            continue
        rol = str(valor).strip()
        roles[canonico] = rol if rol in _ROLES else ROL_PERSONAL
    return roles


def rol_de(telegram_id: str, roles: Mapping[str, str]) -> str:
    """Sin ficha, o con un rol desconocido, el usuario es personal."""
    try:
        clave = str(int(str(telegram_id).strip()))
    except (TypeError, ValueError):
        return ROL_PERSONAL
    rol = roles.get(clave, ROL_PERSONAL)
    return rol if rol in _ROLES else ROL_PERSONAL


def oficina_permitida(
    telegram_id: str,
    roles: Mapping[str, str],
    *,
    bandera: bool,
) -> bool:
    """Oficina solo con rol admin y la bandera encendida. Personal: nunca."""
    if not bandera:
        return False
    return rol_de(telegram_id, roles) == ROL_ADMIN
