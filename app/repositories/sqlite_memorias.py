"""Memoria por capas con índice FTS5. No hace commit."""

import sqlite3
from datetime import datetime
from uuid import UUID

from app.database.fechas import a_texto
from app.repositories.interfaces import RepositorioMemorias


class RepositorioMemoriasSQLite(RepositorioMemorias):
    """Guarda, busca y borra memorias de un solo usuario."""

    def __init__(self, conexion: sqlite3.Connection) -> None:
        """Guarda la conexión ya abierta."""
        self._conexion = conexion

    def guardar(
        self,
        usuario_id: UUID,
        capa: str,
        texto: str,
        creado: datetime,
    ) -> int:
        """Inserta una memoria y devuelve su id."""
        cursor = self._conexion.execute(
            """
            INSERT INTO memorias (usuario_id, capa, texto, creado, olvidada)
            VALUES (?, ?, ?, ?, 0)
            """,
            (str(usuario_id), capa, texto, a_texto(creado)),
        )
        return int(cursor.lastrowid)

    def obtener(self, usuario_id: UUID, memoria_id: int) -> sqlite3.Row | None:
        """Devuelve la memoria si pertenece al usuario y no está olvidada."""
        return self._conexion.execute(
            """
            SELECT id, capa, texto, creado
            FROM memorias
            WHERE id = ? AND usuario_id = ? AND olvidada = 0
            """,
            (memoria_id, str(usuario_id)),
        ).fetchone()

    def buscar(self, usuario_id: UUID, consulta: str, limite: int) -> list[sqlite3.Row]:
        """Busca en FTS5 y descarta las filas de otros usuarios."""
        return list(
            self._conexion.execute(
                """
                SELECT memorias.id, memorias.capa, memorias.texto, memorias.creado
                FROM memorias
                JOIN memorias_fts ON memorias_fts.rowid = memorias.id
                WHERE memorias_fts MATCH ?
                  AND memorias.usuario_id = ?
                  AND memorias.olvidada = 0
                ORDER BY memorias.id DESC
                LIMIT ?
                """,
                (consulta, str(usuario_id), limite),
            )
        )

    def olvidar(self, usuario_id: UUID, memoria_id: int) -> bool:
        """Borra la memoria de ese usuario. ``True`` si existía."""
        cursor = self._conexion.execute(
            "DELETE FROM memorias WHERE id = ? AND usuario_id = ?",
            (memoria_id, str(usuario_id)),
        )
        return cursor.rowcount == 1
