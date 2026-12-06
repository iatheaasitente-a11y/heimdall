from unittest.mock import patch
from urllib.request import Request

import pytest

from app.telegram import conector as modulo
from app.telegram.conector import ErrorTelegram
from tests.test_telegram import TransporteFalso, _conector, entorno  # noqa: F401


@pytest.mark.parametrize(
    "respuesta",
    [
        b'{"ok":true,"result":{}}',
        b'{"ok":true,"result":[1]}',
        b'{"ok":true,"result":[{"update_id":true}]}',
        b'{"ok":true,"result":[{"update_id":"7"}]}',
        b'{"ok":true,"result":[{"mensaje":"sin id"}]}',
    ],
)
def test_actualizaciones_mal_formadas_se_rechazan(entorno, respuesta):  # noqa: F811
    conector = _conector(entorno, transporte=TransporteFalso([respuesta]))

    with pytest.raises(ErrorTelegram):
        conector.obtener_actualizaciones(10, 15)


@pytest.mark.parametrize("respuesta", [b"no es json", b"\xff\xfe", b"[]", b'{"ok":false}'])
def test_respuestas_invalidas_de_telegram_se_rechazan(entorno, respuesta):  # noqa: F811
    conector = _conector(entorno, transporte=TransporteFalso([respuesta]))

    with pytest.raises(ErrorTelegram):
        conector.obtener_actualizaciones(10, 15)


@pytest.mark.parametrize("valor", [True, "5", None, 1.5])
def test_validar_update_id_rechaza_valores_no_enteros(valor):
    with pytest.raises(ErrorTelegram):
        modulo._validar_update_id({"update_id": valor})


def test_validar_update_id_acepta_enteros():
    assert modulo._validar_update_id({"update_id": 12}) == 12


@pytest.mark.parametrize("espera", [True, "10", 0, 51])
def test_validar_esperas_rechaza_espera_invalida(espera):
    with pytest.raises(ValueError):
        modulo._validar_esperas(espera, 60)


@pytest.mark.parametrize("timeout", [True, 0, -1, float("inf"), float("nan"), "5", None])
def test_validar_timeout_http_rechaza_valores_invalidos(timeout):
    with pytest.raises(ValueError):
        modulo._validar_timeout_http(timeout)


def test_transporte_urllib_devuelve_el_cuerpo():
    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b"cuerpo"

    with patch.object(modulo, "urlopen", return_value=Respuesta()):
        assert modulo._transporte_urllib(Request("https://example.invalid"), 5) == b"cuerpo"


def test_transporte_urllib_no_expone_la_url_en_el_error():
    url = "https://example.invalid/bot-secreto/getUpdates"

    with patch.object(modulo, "urlopen", side_effect=OSError(f"fallo en {url}")):
        with pytest.raises(OSError) as error:
            modulo._transporte_urllib(Request(url), 5)

    assert "bot-secreto" not in str(error.value)
    assert error.value.__cause__ is None


def test_formatear_valor_oculta_ids_y_uuid():
    texto = modulo._formatear_valor(
        {
            "id": "no-se-muestra",
            "evento_id": "tampoco",
            "titulo": "dentista",
            "nota": "ref 123e4567-e89b-12d3-a456-426614174000",
            "activo": True,
            "lista": ["a", "b"],
        }
    )

    assert "no-se-muestra" not in texto
    assert "tampoco" not in texto
    assert "123e4567" not in texto
    assert "[identificador]" in texto
    assert "Activo: sí" in texto
    assert "Lista: a; b" in texto
