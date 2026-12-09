import json
import struct
import zlib
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest

from app.llm.interfaz import ErrorRespuestaLLM, RespuestaEstructurada
from app.llm.planificador import PlanificadorModelos
from app.llm.roles import Catalogo, RolModelo
from app.llm.vision import (
    ErrorImagen,
    MotorOllamaVision,
    MotorVisionFalso,
    validar_imagen,
)


def _png(ancho=1, alto=1, relleno=b"") -> bytes:
    def chunk(tipo, datos):
        return (
            struct.pack(">I", len(datos))
            + tipo
            + datos
            + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">II", ancho, alto) + b"\x08\x06\x00\x00\x00")
        + chunk(b"IDAT", zlib.compress(b"\x00") + relleno)
        + chunk(b"IEND", b"")
    )


def _jpeg(ancho=1, alto=1) -> bytes:
    return (
        b"\xff\xd8\xff\xc0"
        + struct.pack(">H", 17)
        + b"\x08"
        + struct.pack(">HH", alto, ancho)
        + b"\x03\x01\x11\x00\x02\x11\x00\x03\x11\x00"
        + b"\xff\xd9"
    )


def _guardar(tmp_path: Path, contenido: bytes, nombre="imagen.png") -> Path:
    ruta = tmp_path / nombre
    ruta.write_bytes(contenido)
    return ruta


@pytest.mark.parametrize("contenido", [_png(), _jpeg()])
def test_acepta_jpeg_y_png_locales(tmp_path, contenido):
    ruta = _guardar(tmp_path, contenido)

    assert validar_imagen(ruta) == contenido


def test_acepta_jpeg_con_datos_tras_el_marcador_eoi(tmp_path):
    contenido = _jpeg() + b"datos posteriores"
    ruta = _guardar(tmp_path, contenido, "imagen.jpg")

    assert validar_imagen(ruta) == contenido


@pytest.mark.parametrize(
    "contenido",
    [b"", b"imagen", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xc0\x00\x01"],
)
def test_rechaza_archivos_vacios_o_no_validos(tmp_path, contenido):
    ruta = _guardar(tmp_path, contenido)

    with pytest.raises(ErrorImagen):
        validar_imagen(ruta)


@pytest.mark.parametrize(
    "ancho,alto",
    [(4097, 1), (1, 4097), (0, 1), (1, 0)],
)
def test_rechaza_dimensiones_fuera_de_limite(tmp_path, ancho, alto):
    ruta = _guardar(tmp_path, _png(ancho, alto))

    with pytest.raises(ErrorImagen, match="dimensiones|4096"):
        validar_imagen(ruta)


def test_acepta_dimensiones_maximas(tmp_path):
    ruta = _guardar(tmp_path, _png(4096, 4096))

    assert validar_imagen(ruta) == _png(4096, 4096)


def test_rechaza_archivos_mayores_de_5_mb(tmp_path):
    ruta = _guardar(tmp_path, _png(relleno=b"x" * 5_000_000))

    with pytest.raises(ErrorImagen, match="5 MB"):
        validar_imagen(ruta)


def test_rechaza_archivo_grande_antes_de_leerlo(tmp_path, monkeypatch):
    ruta = _guardar(tmp_path, _png(relleno=b"x" * 5_000_000))

    def no_leer(_ruta):
        raise AssertionError("El contenido no debe leerse antes del límite de tamaño.")

    monkeypatch.setattr(Path, "read_bytes", no_leer)
    with pytest.raises(ErrorImagen, match="5 MB"):
        validar_imagen(ruta)


def test_acepta_archivo_de_hasta_5_mb(tmp_path):
    relleno = b"x" * (5_000_000 - len(_png()))
    ruta = _guardar(tmp_path, _png(relleno=relleno))

    assert len(validar_imagen(ruta)) == 5_000_000


def test_rechaza_enlace_simbolico(tmp_path):
    destino = _guardar(tmp_path, _png(), "destino.png")
    enlace = tmp_path / "enlace.png"
    try:
        enlace.symlink_to(destino)
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"El sistema no permite crear enlaces simbólicos: {error}")

    with pytest.raises(ErrorImagen, match="simbólicos"):
        validar_imagen(enlace)


def test_motor_falso_valida_y_devuelve_respuesta_prefijada(tmp_path):
    ruta = _guardar(tmp_path, _png())
    respuesta = RespuestaEstructurada("leer_imagen", {"texto": "hola"}, 0.9)
    motor = MotorVisionFalso([respuesta])

    assert motor.interpretar_imagen(ruta, "Lee el texto") == respuesta
    assert motor.imagenes == [ruta]
    assert motor.instrucciones == ["Lee el texto"]


def test_motor_ollama_envia_imagen_y_lee_salida_estructurada(tmp_path):
    ruta = _guardar(tmp_path, _png())
    datos = {"intencion": "leer_imagen", "campos": {"texto": "hola"}, "confianza": 0.9}
    respuesta_http = {"message": {"content": json.dumps(datos)}}
    motor = MotorOllamaVision(modelo="modelo-vision")

    with patch(
        "app.llm.vision.urlopen",
        return_value=BytesIO(json.dumps(respuesta_http).encode("utf-8")),
    ) as urlopen:
        respuesta = motor.interpretar_imagen(ruta, "Lee el texto")

    assert respuesta == RespuestaEstructurada(**datos)
    solicitud = json.loads(urlopen.call_args.args[0].data)
    assert solicitud["messages"][0]["content"] == "Lee el texto"
    assert solicitud["messages"][0]["images"]
    assert solicitud["options"] == {"temperature": 0}
    assert solicitud["keep_alive"] == "30m"


def test_motor_ollama_rechaza_respuesta_estructurada_invalida(tmp_path):
    ruta = _guardar(tmp_path, _png())
    motor = MotorOllamaVision(modelo="modelo-vision")

    with patch(
        "app.llm.vision.urlopen",
        return_value=BytesIO(b'{"message":{"content":"{}"}}'),
    ):
        with pytest.raises(ErrorRespuestaLLM, match="esquema"):
            motor.interpretar_imagen(ruta, "Lee el texto")


def test_planificador_usa_bytes_validados_sin_releer_el_archivo(tmp_path, monkeypatch):
    ruta = _guardar(tmp_path, _png())
    llamadas = []
    respuesta = RespuestaEstructurada("leer_imagen", {}, 0.9)
    leer_bytes = Path.read_bytes
    lecturas = 0

    def contar_lecturas(ruta_leida):
        nonlocal lecturas
        lecturas += 1
        return leer_bytes(ruta_leida)

    monkeypatch.setattr(Path, "read_bytes", contar_lecturas)

    class MotorFalso:
        def modelos_cargados(self, timeout):
            llamadas.append(("modelos", timeout))
            return ("modelo-vision",)

        def calentar(self, timeout=None):
            raise AssertionError("El modelo ya está cargado.")

        def descargar(self, timeout, modelo=None):
            raise AssertionError("No debe descargar.")

        def interpretar(self, historial, herramientas):
            raise AssertionError("Debe interpretar imagen.")

        def interpretar_imagen(self, imagen, instruccion):
            llamadas.append(("imagen", imagen, instruccion))
            return respuesta

    planificador = PlanificadorModelos(
        Catalogo({RolModelo.VISION: "modelo-vision"}),
        lambda configuracion: MotorFalso(),
    )

    assert planificador.interpretar_imagen(
        RolModelo.VISION, ruta, "Describe"
    ) == respuesta
    assert ("imagen", _png(), "Describe") in llamadas
    assert lecturas == 1


def test_planificador_rechaza_roles_que_no_son_de_imagen(tmp_path):
    planificador = PlanificadorModelos(Catalogo({}))

    with pytest.raises(ValueError, match="VISION u OCR"):
        planificador.interpretar_imagen(RolModelo.TEXTO, tmp_path / "imagen.png", "")


def test_planificador_valida_antes_de_crear_motor(tmp_path):
    creada = False

    def fabrica(_configuracion):
        nonlocal creada
        creada = True
        raise AssertionError("No debe crear un motor para una imagen inválida.")

    planificador = PlanificadorModelos(
        Catalogo({RolModelo.VISION: "modelo-vision"}),
        fabrica,
    )

    with pytest.raises(ErrorImagen):
        planificador.interpretar_imagen(
            RolModelo.VISION,
            _guardar(tmp_path, b"no es imagen"),
            "Describe",
        )

    assert not creada


def test_rechaza_enlaces_simbolicos(tmp_path):
    real = _guardar(tmp_path, _png())
    enlace = tmp_path / "enlace.png"
    enlace.symlink_to(real)

    with pytest.raises(ErrorImagen, match="enlaces simbólicos"):
        validar_imagen(enlace)


def test_rechaza_archivo_vacio_y_formato_desconocido(tmp_path):
    with pytest.raises(ErrorImagen, match="vacía"):
        validar_imagen(_guardar(tmp_path, b"", "vacia.png"))
    with pytest.raises(ErrorImagen, match="JPEG o PNG"):
        validar_imagen(b"GIF89a-no-admitido")


def test_rechaza_imagen_demasiado_grande_en_disco(tmp_path):
    ruta = _guardar(tmp_path, b"\x00" * (5 * 1024 * 1024 + 1), "grande.png")

    with pytest.raises(ErrorImagen, match="5 MB"):
        validar_imagen(ruta)


def test_rechaza_lados_mayores_de_4096_en_png_y_jpeg():
    with pytest.raises(ErrorImagen, match="4096"):
        validar_imagen(_png(ancho=4097, alto=1))
    with pytest.raises(ErrorImagen, match="4096"):
        validar_imagen(_jpeg(ancho=1, alto=4097))


def test_rechaza_png_corrupto():
    png = _png()
    with pytest.raises(ErrorImagen, match="incompleto"):
        validar_imagen(png[:20])
    with pytest.raises(ErrorImagen, match="IHDR"):
        validar_imagen(png[:12] + b"XXXX" + png[16:])
    with pytest.raises(ErrorImagen, match="suma de comprobación"):
        validar_imagen(png[:29] + b"\x00\x00\x00\x00" + png[33:])
    with pytest.raises(ErrorImagen, match="incompleto"):
        validar_imagen(png[:-12])


def test_rechaza_jpeg_sin_dimensiones_o_sin_final():
    jpeg = _jpeg()
    with pytest.raises(ErrorImagen, match="dimensiones"):
        validar_imagen(b"\xff\xd8\xff\xd9")
    with pytest.raises(ErrorImagen, match="incompleto"):
        validar_imagen(jpeg[:-2])


def test_motor_falso_sin_respuestas_falla_con_error_claro():
    motor = MotorVisionFalso([])

    with pytest.raises(RuntimeError, match="no tiene respuestas configuradas"):
        motor.interpretar_imagen(_png(), "describe")

    assert motor.instrucciones == ["describe"]
