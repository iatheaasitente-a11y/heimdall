"""Comprobaciones de texto sobre arrancar_heimdall.ps1 (aquí no hay PowerShell)."""

import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "arrancar_heimdall.ps1"


def _texto() -> str:
    return SCRIPT.read_text(encoding="utf-8-sig")


def test_el_script_respeta_la_url_de_ollama_del_entorno():
    texto = _texto()

    assert "$env:HEIMDALL_OLLAMA_URL" in texto
    assert '/api/chat/?$' in texto


def test_el_script_solo_usa_127_0_0_1_como_valor_por_defecto():
    lineas = [linea for linea in _texto().splitlines() if "127.0.0.1" in linea]

    assert len(lineas) == 1
    assert "else" in lineas[0]


def test_el_script_no_contiene_secretos_ni_ips_fijas():
    texto = _texto()

    assert not re.search(r"\d{8,}:[A-Za-z0-9_-]{30,}", texto)
    ips = set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", texto))
    assert ips <= {"127.0.0.1"}
