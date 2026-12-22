"""Día y celdas de 24 h sobre SQLite."""

import sqlite3
from uuid import UUID, uuid4

from app.repositories.interfaces import RepositorioDia


class RepositorioDiaSQLite(RepositorioDia):
    """Lee y escribe ``dias`` y ``bloques_dia``. No hace commit."""

    def __init__(self, conexion: sqlite3.Connection) -> None:
        """Guarda la conexión ya abierta."""
        self._conexion = conexion

    def asegurar_dia(self, usuario_id: UUID, fecha: str) -> str:
        """Crea la fila del día si no existe y devuelve su id."""
        fila = self._conexion.execute(
            "SELECT id FROM dias WHERE usuario_id = ? AND fecha = ?",
            (str(usuario_id), fecha),
        ).fetchone()
        if fila is not None:
            return str(fila["id"])
        dia_id = str(uuid4())
        self._conexion.execute(
            """
            INSERT INTO dias (id, usuario_id, fecha, resumen, reflexion)
            VALUES (?, ?, ?, '', '')
            """,
            (dia_id, str(usuario_id), fecha),
        )
        return dia_id

    def obtener_dia(self, usuario_id: UUID, fecha: str) -> sqlite3.Row | None:
        """Devuelve la fila del día, o None si todavía no existe."""
        return self._conexion.execute(
            """
            SELECT resumen, reflexion, sueno_horas, animo, energia
            FROM dias WHERE usuario_id = ? AND fecha = ?
            """,
            (str(usuario_id), fecha),
        ).fetchone()

    def anotar_bloque(
        self,
        usuario_id: UUID,
        fecha: str,
        hora: int,
        actividad: str,
        categoria: str,
        animo: int | None,
        energia: int | None,
        nota: str,
        origen: str,
    ) -> None:
        """Crea o sustituye la celda de esa hora."""
        self.asegurar_dia(usuario_id, fecha)
        self._conexion.execute(
            """
            INSERT INTO bloques_dia (
                id, usuario_id, fecha, hora, actividad, categoria,
                animo, energia, nota, origen
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(usuario_id, fecha, hora) DO UPDATE SET
                actividad = excluded.actividad,
                categoria = excluded.categoria,
                animo = excluded.animo,
                energia = excluded.energia,
                nota = excluded.nota,
                origen = excluded.origen
            """,
            (
                str(uuid4()),
                str(usuario_id),
                fecha,
                hora,
                actividad,
                categoria,
                animo,
                energia,
                nota,
                origen,
            ),
        )

    def bloques(self, usuario_id: UUID, fecha: str) -> list[sqlite3.Row]:
        """Devuelve las celdas de ese usuario y fecha, ordenadas por hora."""
        return list(
            self._conexion.execute(
                """
                SELECT hora, actividad, categoria, animo, energia, nota, origen
                FROM bloques_dia
                WHERE usuario_id = ? AND fecha = ?
                ORDER BY hora
                """,
                (str(usuario_id), fecha),
            )
        )

    def actualizar_resumen(
        self,
        usuario_id: UUID,
        fecha: str,
        resumen: str,
        reflexion: str,
        sueno_horas: float | None,
        animo: int | None,
        energia: int | None,
    ) -> None:
        """Actualiza el resumen del día. La fila debe existir."""
        self.asegurar_dia(usuario_id, fecha)
        self._conexion.execute(
            """
            UPDATE dias
            SET resumen = ?, reflexion = ?, sueno_horas = ?, animo = ?, energia = ?
            WHERE usuario_id = ? AND fecha = ?
            """,
            (resumen, reflexion, sueno_horas, animo, energia, str(usuario_id), fecha),
        )
