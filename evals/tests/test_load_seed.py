"""`scripts/load_seed.py`: conexión en local y en la nube sin contraseña (14 B.8b)."""

import importlib.util
from pathlib import Path
from types import ModuleType

from pydantic import SecretStr

from genaipocs_core.config import PostgresSettings

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "load_seed.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("load_seed", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_local_uses_the_password_and_no_tls() -> None:
    settings = PostgresSettings(
        host="127.0.0.1", user="genaipocs", password=SecretStr("p@ss"), auth="password"
    )
    args = _load().connection_args(settings)
    assert (args["user"], args["password"]) == ("genaipocs", "p@ss")
    assert "ssl" not in args


def test_entra_user_with_url_characters_gets_tls_and_a_token_function() -> None:
    settings = PostgresSettings(
        host="psql.example", user="ana_x#EXT#@genaipocs.example", auth="azure", ssl="require"
    )
    args = _load().connection_args(settings)
    assert args["user"] == "ana_x#EXT#@genaipocs.example"  # tal cual: no pasa por una URL
    assert callable(args["password"])
    assert args["ssl"] == "require"
