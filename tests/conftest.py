import pytest


@pytest.fixture(autouse=True)
def _sin_url_de_ollama_del_entorno(monkeypatch):
    """Los tests no dependen de la dirección de Ollama de quien los ejecuta."""
    monkeypatch.delenv("HEIMDALL_OLLAMA_URL", raising=False)
