"""`scripts/build_azure_functions.py`: cada zip lleva justo lo que importa su Function App (14 B.6).

Sin red: se comprueba el recorrido de los `import`, las versiones de `uv.lock` y el zip sobre un
directorio de prueba. La instalación de las dependencias la prueba la CI
(`.github/workflows/functions-azure.yml`), que además importa la app desde el zip.
"""

import importlib.util
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_azure_functions.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_azure_functions", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # @dataclass busca su módulo en sys.modules al crear la clase.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


build = _load()


def test_sweeper_zip_leaves_out_the_other_clouds() -> None:
    files, _ = build.closure(build.APPS["sweeper"])
    assert {"azure.py", "runner.py", "sweep.py", "policy.py"} <= files
    assert not files & {"aws.py", "gcp.py", "gcp_http.py", "__main__.py"}


def test_review_zip_leaves_out_the_test_doubles() -> None:
    files, _ = build.closure(build.APPS["review"])
    assert files == {"__init__.py", "handlers.py", "orchestration.py"}


@pytest.mark.parametrize("name", ["sweeper", "review"])
def test_every_third_party_import_is_a_locked_dependency(name: str) -> None:
    app = build.APPS[name]
    _, third_party = build.closure(app)
    locked = build.locked_versions(app.packages)
    missing = {m for m in third_party if build.distribution_of(m) not in locked}
    assert not missing, f"{name}: módulos sin distribución en el paquete: {sorted(missing)}"


def test_sweeper_brings_the_identity_imported_at_runtime() -> None:
    # runner importa azure.identity dentro de una función: un recorrido solo de nivel de módulo
    # lo perdería y el barrido fallaría en la nube al primer disparo.
    _, third_party = build.closure(build.APPS["sweeper"])
    assert "azure.identity" in third_party


def test_locked_versions_follow_transitive_dependencies() -> None:
    pins = build.locked_versions(("azure-identity",))
    assert {"azure-identity", "azure-core", "msal"} <= pins.keys()


def test_installer_and_machine_files_stay_out() -> None:
    site = build.SITE_PACKAGES
    assert not build.packaged(site / "bin" / "normalizer")
    assert not build.packaged(site / "httpx-0.28.1.dist-info" / "RECORD")
    assert not build.packaged(Path("cloud_sweeper") / "__pycache__" / "x.pyc")
    assert build.packaged(site / "httpx-0.28.1.dist-info" / "METADATA")
    assert build.packaged(Path("function_app.py"))


def test_zip_is_reproducible(tmp_path: Path) -> None:
    staging = tmp_path / "app"
    (staging / "pkg").mkdir(parents=True)
    (staging / "function_app.py").write_text("import pkg\n", encoding="utf-8")
    (staging / "pkg" / "B.py").write_text("b = 1\n", encoding="utf-8")
    (staging / "pkg" / "a.py").write_text("a = 1\n", encoding="utf-8")
    first, second = tmp_path / "1.zip", tmp_path / "2.zip"
    assert build.write_zip(staging, first) == build.write_zip(staging, second)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive:
        assert archive.namelist() == ["function_app.py", "pkg/B.py", "pkg/a.py"]
        assert {i.date_time for i in archive.infolist()} == {build.FIXED_TIME}


@pytest.mark.parametrize("name", ["sweeper", "review"])
def test_expected_functions_are_the_registered_ones(name: str) -> None:
    # --smoke compara con esta lista desde el zip; aquí, con el entorno del monorepo, para que no
    # se quede atrás al añadir o renombrar una función.
    app = build.APPS[name]
    spec = importlib.util.spec_from_file_location(
        f"function_app_{name}", app.app_dir / "function_app.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    registered = sorted(f.get_function_name() for f in module.app.get_functions())
    assert registered == sorted(app.functions)
