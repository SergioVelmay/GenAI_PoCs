"""Fase 14 A.11: configuración del entorno desde un almacén remoto (App Configuration), sin red."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from genaipocs_core.adapters.azure_app_configuration import AzureAppConfigurationSource
from genaipocs_core.adapters.memory import InMemoryConfigurationSource
from genaipocs_core.config import (
    AppConfigBootstrap,
    Settings,
    nest_configuration,
    remote_configuration,
    set_configuration_source,
    with_remote_configuration,
)
from genaipocs_core.ports.configuration import ConfigurationUnavailableError

STORE = {
    "ENVIRONMENT": "dev",
    "AZURE_SEARCH:ENDPOINT": "https://srch-genaipocs-dev-swc-001.search.windows.net",
    "AZURE_SEARCH:INDEX_NAME": "knowledge",
    "AZURE_OPENAI:CHAT_DEPLOYMENT": "gpt-5.6-terra",
    "COSMOS:EMULATOR": "false",
    # Referencia a Key Vault: el adaptador la entrega ya resuelta.
    "LANGFUSE:SECRET_KEY": "sk-lf-de-prueba",
    # Valor JSON (content type application/json): llega deserializado.
    "LLM_GATEWAY:FALLBACK_PROVIDERS": ["aws"],
    # Claves que ningún modelo conoce: se ignoran.
    "SMOKE:SECRET": "x",
}


AZURE_POSTGRES = {
    "POSTGRES:HOST": "psql.example",
    "POSTGRES:AUTH": "azure",
    "POSTGRES:SSL": "require",
}


def test_nest_configuration_mirrors_env_var_nesting() -> None:
    nested = nest_configuration({"AZURE_SEARCH:ENDPOINT": "e", "ENVIRONMENT": "dev"})
    assert nested == {"azure_search": {"endpoint": "e"}, "environment": "dev"}


def test_nest_configuration_with_prefix_keeps_only_its_keys() -> None:
    nested = nest_configuration(
        {"INDEXER:BROKER": "servicebus", "AZURE_SEARCH:ENDPOINT": "e"}, env_prefix="INDEXER__"
    )
    assert nested == {"broker": "servicebus"}


def test_nest_configuration_ignores_empty_values() -> None:
    assert nest_configuration({"AZURE_SEARCH:ENDPOINT": ""}) == {}


def test_nest_configuration_rejects_a_key_that_is_also_a_group() -> None:
    with pytest.raises(ValueError, match="choca"):
        nest_configuration({"AZURE_SEARCH": "x", "AZURE_SEARCH:ENDPOINT": "e"})


def test_settings_read_the_store() -> None:
    set_configuration_source(InMemoryConfigurationSource(STORE))
    settings = Settings(_env_file=None)
    assert settings.environment == "dev"
    assert settings.azure_search.endpoint == STORE["AZURE_SEARCH:ENDPOINT"]
    assert settings.azure_openai.chat_deployment == "gpt-5.6-terra"
    assert settings.cosmos.emulator is False
    assert settings.langfuse.secret_key.get_secret_value() == "sk-lf-de-prueba"
    assert [p.value for p in settings.llm_gateway.fallback_providers] == ["aws"]


def test_env_vars_win_over_the_store_and_merge_by_key(monkeypatch: pytest.MonkeyPatch) -> None:
    set_configuration_source(InMemoryConfigurationSource(STORE))
    monkeypatch.setenv("AZURE_SEARCH__INDEX_NAME", "knowledge-v2")
    settings = Settings(_env_file=None)
    assert settings.azure_search.index_name == "knowledge-v2"
    # El resto del grupo sigue saliendo del almacén.
    assert settings.azure_search.endpoint == STORE["AZURE_SEARCH:ENDPOINT"]


def test_the_store_wins_over_the_dotenv(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "AZURE_SEARCH__ENDPOINT=http://127.0.0.1:9999\nAZURE_SEARCH__API_KEY=local\n",
        encoding="utf-8",
    )
    set_configuration_source(InMemoryConfigurationSource(STORE))
    settings = Settings(_env_file=dotenv)
    assert settings.azure_search.endpoint == STORE["AZURE_SEARCH:ENDPOINT"]
    # El grupo es del almacén: la clave local del .env no se mezcla en él.
    assert settings.azure_search.api_key is None


def test_the_dotenv_does_not_mix_into_groups_the_store_defines(tmp_path: Path) -> None:
    # 14 A.11: con POSTGRES:AUTH=azure del almacén, el POSTGRES__PASSWORD local del .env daba una
    # configuración imposible (Entra ID con contraseña) y Settings no validaba.
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "POSTGRES__PASSWORD=local\nPOSTGRES__PORT=5433\nRABBITMQ__HOST=rabbit.local\n",
        encoding="utf-8",
    )
    set_configuration_source(InMemoryConfigurationSource(AZURE_POSTGRES))
    settings = Settings(_env_file=dotenv)
    assert settings.postgres.auth == "azure"
    assert settings.postgres.port == 5432  # el valor por defecto, no el del .env
    # Los grupos que el almacén no define siguen saliendo del .env.
    assert settings.rabbitmq.host == "rabbit.local"


def test_shell_variables_still_mix_into_store_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES__PORT", "6432")
    set_configuration_source(InMemoryConfigurationSource(AZURE_POSTGRES))
    settings = Settings(_env_file=None)
    assert (settings.postgres.host, settings.postgres.port) == ("psql.example", 6432)


def test_the_store_is_read_once_per_process() -> None:
    source = InMemoryConfigurationSource(STORE)
    set_configuration_source(source)
    Settings(_env_file=None)
    Settings(_env_file=None)
    assert source.loads == 1


def test_without_endpoint_there_is_no_remote_configuration() -> None:
    assert AppConfigBootstrap().endpoint == ""
    assert remote_configuration() == {}
    assert Settings(_env_file=None).environment == "local"


def test_bootstrap_does_not_read_the_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("APP_CONFIG__ENDPOINT=https://appcs.example\n", encoding="utf-8")
    assert AppConfigBootstrap().endpoint == ""


def test_endpoint_builds_the_azure_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[tuple[str, str]] = []

    def fake_load(self: AzureAppConfigurationSource) -> dict[str, object]:
        built.append((self._endpoint, self._label))
        return {"ENVIRONMENT": "dev"}

    monkeypatch.setattr(AzureAppConfigurationSource, "load", fake_load)
    monkeypatch.setenv("APP_CONFIG__ENDPOINT", "https://appcs-genaipocs-dev-swc-001.azconfig.io")
    monkeypatch.setenv("APP_CONFIG__LABEL", "B")
    assert Settings(_env_file=None).environment == "dev"
    assert Settings(_env_file=None).environment == "dev"
    assert built == [("https://appcs-genaipocs-dev-swc-001.azconfig.io", "B")]


def test_unreachable_store_stops_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_load(self: AzureAppConfigurationSource) -> dict[str, object]:
        raise ConfigurationUnavailableError("sin red")

    monkeypatch.setattr(AzureAppConfigurationSource, "load", failing_load)
    monkeypatch.setenv("APP_CONFIG__ENDPOINT", "https://appcs.example")
    with pytest.raises(ConfigurationUnavailableError):
        Settings(_env_file=None)


class _Broker(BaseModel):
    name: str = "rabbitmq"


class _ServiceSettings(BaseSettings):
    """Un servicio con prefijo propio (como `INDEXER__`) que se suma al almacén."""

    model_config = SettingsConfigDict(env_prefix="WORKER__", env_nested_delimiter="__")

    mode: Literal["local", "cloud"] = "local"
    broker: _Broker = _Broker()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return with_remote_configuration(
            settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        )


def test_prefixed_settings_read_only_their_keys() -> None:
    set_configuration_source(
        InMemoryConfigurationSource({"WORKER:MODE": "cloud", "WORKER:BROKER:NAME": "servicebus"})
    )
    settings = _ServiceSettings()
    assert settings.mode == "cloud"
    assert settings.broker.name == "servicebus"
