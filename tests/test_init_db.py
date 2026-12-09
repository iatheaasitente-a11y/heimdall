import sqlite3

import pytest

from app.database import init_db
from app.database.connection import crear_conexion, sesion_sqlite
from app.database.esquema import esquema_completo


def test_inicializar_base_datos_crea_carpeta_y_esquema(tmp_path):
    ruta = tmp_path / "datos" / "heimdall.sqlite3"

    init_db.inicializar_base_datos(ruta)

    conexion = crear_conexion(ruta)
    try:
        assert esquema_completo(conexion)
    finally:
        conexion.close()


def test_inicializar_base_datos_se_puede_repetir(tmp_path):
    ruta = tmp_path / "heimdall.sqlite3"

    init_db.inicializar_base_datos(ruta)
    init_db.inicializar_base_datos(ruta)


def test_inicializar_base_datos_falla_si_el_esquema_queda_incompleto(tmp_path, monkeypatch):
    monkeypatch.setattr(init_db, "esquema_completo", lambda _conexion: False)

    with pytest.raises(RuntimeError, match="no quedó completamente creado"):
        init_db.inicializar_base_datos(tmp_path / "heimdall.sqlite3")


def test_main_inicializa_la_base_indicada(tmp_path, monkeypatch, capsys):
    ruta = tmp_path / "heimdall.sqlite3"
    monkeypatch.setattr("sys.argv", ["init_db", "--database", str(ruta)])

    init_db.main()

    assert ruta.exists()
    assert "Base de datos inicializada" in capsys.readouterr().out


def test_sesion_sqlite_hace_rollback_y_relanza_el_error(tmp_path):
    ruta = tmp_path / "heimdall.sqlite3"
    with sesion_sqlite(ruta) as conexion:
        conexion.execute("CREATE TABLE prueba (valor INTEGER)")

    with pytest.raises(ValueError, match="fallo"):
        with sesion_sqlite(ruta) as conexion:
            conexion.execute("INSERT INTO prueba VALUES (1)")
            raise ValueError("fallo")

    with sesion_sqlite(ruta) as conexion:
        assert conexion.execute("SELECT COUNT(*) FROM prueba").fetchone()[0] == 0


def test_crear_conexion_cierra_y_relanza_si_no_activa_wal(tmp_path, monkeypatch):
    cerradas = []

    class ConexionFalsa:
        row_factory = None

        def execute(self, sql):
            class Resultado:
                def fetchone(self):
                    return ("delete",)

            return Resultado()

        def close(self):
            cerradas.append(True)

    monkeypatch.setattr(sqlite3, "connect", lambda _ruta: ConexionFalsa())

    with pytest.raises(RuntimeError, match="WAL"):
        crear_conexion(tmp_path / "heimdall.sqlite3")

    assert cerradas == [True]
