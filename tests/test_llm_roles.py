from typing import cast

import pytest

from app.llm.roles import (
    Catalogo,
    ModeloConfigurado,
    PoliticaRol,
    RolModelo,
    confianza_suficiente,
    normalizar_nombre_modelo,
)


@pytest.mark.parametrize(
    "rol,inferencia",
    [
        (RolModelo.TEXTO, 45),
        (RolModelo.ENRUTADOR, 15),
        (RolModelo.VISION, 60),
        (RolModelo.OCR, 60),
        (RolModelo.VOZ, 45),
    ],
)
def test_catalogo_asigna_plazos_aprobados_por_rol(rol, inferencia):
    configuracion = Catalogo({rol: "modelo-elegido"}).obtener(rol)

    assert configuracion == ModeloConfigurado(
        "modelo-elegido",
        PoliticaRol(150, 10, 60, inferencia, 0.70),
        rol,
    )


def test_catalogo_deja_apagados_los_roles_no_inyectados():
    catalogo = Catalogo({RolModelo.TEXTO: "modelo-elegido"})
    texto = catalogo.obtener(RolModelo.TEXTO)

    assert texto is not None
    assert texto.nombre == "modelo-elegido:latest"
    assert catalogo.obtener(RolModelo.OCR) is None


@pytest.mark.parametrize("nombre", ["", "  "])
def test_catalogo_rechaza_nombres_vacios(nombre):
    with pytest.raises(ValueError, match="no puede estar vacío"):
        Catalogo({RolModelo.TEXTO: nombre})


def test_catalogo_rechaza_clave_que_no_es_rol():
    with pytest.raises(TypeError, match="RolModelo"):
        Catalogo(cast(dict[RolModelo, str], {"texto": "modelo-elegido"}))


def test_catalogo_recorta_el_nombre_de_modelo_inyectado():
    configuracion = Catalogo({RolModelo.TEXTO: "  modelo-elegido  "}).obtener(
        RolModelo.TEXTO
    )

    assert configuracion is not None
    assert configuracion.nombre == "modelo-elegido:latest"


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        (" modelo ", "modelo:latest"),
        ("modelo:latest", "modelo:latest"),
        ("modelo:3b", "modelo:3b"),
        ("equipo/modelo", "equipo/modelo:latest"),
        ("equipo/modelo:3b", "equipo/modelo:3b"),
    ],
)
def test_normaliza_etiqueta_sin_alterar_etiquetas_existentes(entrada, esperado):
    assert normalizar_nombre_modelo(entrada) == esperado


def test_rechaza_etiqueta_de_modelo_vacia():
    with pytest.raises(ValueError, match="etiqueta"):
        normalizar_nombre_modelo("modelo:")


@pytest.mark.parametrize(
    "valores",
    [
        (0, 10, 60, 45, 0.70),
        (150, float("inf"), 60, 45, 0.70),
        (150, 10, 60, 45, float("nan")),
        (150, 10, 60, 45, 1.1),
    ],
)
def test_politica_rechaza_plazos_o_confianza_invalidos(valores):
    with pytest.raises(ValueError):
        PoliticaRol(*valores)


@pytest.mark.parametrize(
    "confianza",
    [
        None,
        "alta",
        True,
        float("nan"),
        float("inf"),
        -0.1,
        1.1,
        pytest.param(10**10000, id="integer-overflow"),
    ],
)
def test_confianza_invalida_se_considera_baja(confianza):
    assert confianza_suficiente(confianza, 0.70) is False


def test_confianza_igual_al_umbral_es_suficiente():
    assert confianza_suficiente(0.70, 0.70) is True


def test_normalizar_nombre_modelo_rechaza_tipo_y_vacio():
    from app.llm.roles import normalizar_nombre_modelo

    with pytest.raises(TypeError):
        normalizar_nombre_modelo(cast(str, 5))
    with pytest.raises(ValueError):
        normalizar_nombre_modelo("   ")


def test_normalizar_nombre_modelo_anade_latest_y_respeta_la_etiqueta():
    from app.llm.roles import normalizar_nombre_modelo

    assert normalizar_nombre_modelo(" qwen3 ") == "qwen3:latest"
    assert normalizar_nombre_modelo("qwen3:4b") == "qwen3:4b"
    assert normalizar_nombre_modelo("casa:11434/qwen3") == "casa:11434/qwen3:latest"


def test_catalogo_rechaza_claves_invalidas_y_roles_sin_politica():
    from app.llm.roles import Catalogo, RolModelo

    with pytest.raises(TypeError):
        Catalogo(cast(dict, {"texto": "qwen3:4b"}))
    with pytest.raises(ValueError, match="No hay política"):
        Catalogo({RolModelo.TEXTO: "qwen3:4b"}, politicas={})


def test_catalogo_obtener_valida_el_rol_y_devuelve_none_si_esta_apagado():
    from app.llm.roles import Catalogo, RolModelo

    catalogo = Catalogo({RolModelo.TEXTO: "qwen3:4b"})

    assert catalogo.obtener(RolModelo.TEXTO).nombre == "qwen3:4b"
    assert catalogo.obtener(RolModelo.VISION) is None
    with pytest.raises(TypeError):
        catalogo.obtener(cast(RolModelo, "texto"))


@pytest.mark.parametrize(
    "valor,minimo,esperado",
    [(0.9, 0.7, True), (0.7, 0.7, True), (0.5, 0.7, False), (1.2, 0.7, False),
     (float("nan"), 0.7, False), (True, 0.7, False), ("0.9", 0.7, False), (None, 0.7, False)],
)
def test_confianza_suficiente(valor, minimo, esperado):
    from app.llm.roles import confianza_suficiente

    assert confianza_suficiente(valor, minimo) is esperado
