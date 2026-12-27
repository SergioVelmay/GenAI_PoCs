"""Configuración del orquestador: un error de arranque no enseña valores en los logs."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from orchestrator.settings import OrchestratorSettings


def test_startup_error_names_the_field_and_hides_the_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ORCHESTRATOR__BROKER", "VALOR-FALSO")
    with pytest.raises(ValidationError, match="broker") as error:
        OrchestratorSettings(_env_file=None)
    assert "VALOR-FALSO" not in str(error.value)
    assert "input_value" not in str(error.value)
