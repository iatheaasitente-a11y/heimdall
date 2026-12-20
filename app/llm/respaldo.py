"""Motor principal y respaldo. Si el primero falla, se usa el segundo."""

import logging
from collections.abc import Mapping, Sequence

from app.llm.interfaz import ErrorRespuestaLLM, MotorLLM, RespuestaEstructurada

_FALLOS_PRINCIPAL = (OSError, TimeoutError, ErrorRespuestaLLM, ValueError)

_LOG = logging.getLogger(__name__)


class MotorConRespaldo(MotorLLM):
    """Prueba el motor principal y, si no responde, el de respaldo."""

    def __init__(self, principal: MotorLLM, respaldo: MotorLLM) -> None:
        """Guarda los dos motores. No abre conexiones todavía."""
        self._principal = principal
        self._respaldo = respaldo

    def disponible(self, timeout: float = 2.0) -> bool:
        """``True`` si al menos uno de los dos motores responde."""
        if _disponible(self._principal, timeout):
            return True
        return _disponible(self._respaldo, timeout)

    def interpretar(
        self,
        historial: Sequence[Mapping[str, str]],
        herramientas: Sequence[Mapping[str, object]],
    ) -> RespuestaEstructurada:
        """Interpreta con el principal o, si falla, con el respaldo."""
        return self._llamar("interpretar", historial, herramientas)

    def conversar(
        self,
        historial: Sequence[Mapping[str, str]],
        herramientas: Sequence[Mapping[str, object]],
    ):
        """Conversa con el principal o, si falla, con el respaldo."""
        return self._llamar("conversar", historial, herramientas)

    def _llamar(self, metodo: str, *args):
        try:
            return getattr(self._principal, metodo)(*args)
        except _FALLOS_PRINCIPAL as error:
            _LOG.warning(
                "El motor principal falló (%s); uso el respaldo.",
                type(error).__name__,
            )
            return getattr(self._respaldo, metodo)(*args)


def _disponible(motor: MotorLLM, timeout: float) -> bool:
    preguntar = getattr(motor, "disponible", None)
    if not callable(preguntar):
        return True
    try:
        return bool(preguntar(timeout))
    except (OSError, ValueError):
        return False
