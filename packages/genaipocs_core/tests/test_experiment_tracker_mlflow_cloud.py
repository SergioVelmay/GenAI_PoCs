"""MLflow gestionado (12.P3): el mismo `MlflowExperimentTracker` con SageMaker y Azure ML.

Dos niveles:
- Con un doble del módulo `mlflow` (corre en la CI, sin el extra `llmops`): URI, credenciales
  solo durante el registro y artefactos como parámetro en Azure ML.
- Con MLflow y `sagemaker-mlflow` de verdad (extra `llmops`; se saltan sin él) contra un servidor
  HTTP local que imita la API REST de MLflow y guarda cada petición: se ve la ruta exacta que
  pide Azure ML (`/mlflow/v2.0/<workspace>/api/2.0/mlflow/...`) con su `Bearer`, y la firma
  SigV4 del plugin de SageMaker con la cabecera de la MLflow App.
"""

from __future__ import annotations

import importlib.util
import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from genaipocs_core.adapters.experiment_trackers import (
    AZUREML_TOKEN_SCOPE,
    MlflowExperimentTracker,
    _bearer,
    azureml_rest_uri,
)
from genaipocs_core.config import LlmopsSettings, Settings
from genaipocs_core.ports.experiments import ExperimentRun

needs_llmops = pytest.mark.skipif(
    importlib.util.find_spec("mlflow") is None
    or importlib.util.find_spec("sagemaker_mlflow") is None,
    reason="extra llmops: uv sync --all-packages --extra llmops",
)

WORKSPACE = (
    "/subscriptions/0000/resourceGroups/rg-genaipocs-dev"
    "/providers/Microsoft.MachineLearningServices/workspaces/mlw-genaipocs-dev"
)
AZUREML_URI = f"azureml://swedencentral.api.azureml.ms/mlflow/v1.0{WORKSPACE}"
APP_ARN = "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/app-abc123"


def _run(report: Path) -> ExperimentRun:
    return ExperimentRun(
        "harness-on-vs-off",
        "tratamiento",
        {"flavor": "native"},
        {"pass_rate": 0.9},
        {"role": "treatment"},
        (report,),
    )


class FakeMlflow:
    """Lo que el tracker usa del módulo `mlflow`; anota el token visible en cada llamada."""

    def __init__(self) -> None:
        self.uri = ""
        self.calls: list[tuple[str, Any, str | None]] = []
        self.experiments: set[str] = set()

    def _note(self, name: str, value: Any = None) -> None:
        self.calls.append((name, value, os.environ.get("MLFLOW_TRACKING_TOKEN")))

    def set_tracking_uri(self, uri: str) -> None:
        self.uri = uri

    def get_experiment_by_name(self, name: str) -> object | None:
        self._note("get_experiment_by_name", name)
        return name if name in self.experiments else None

    def create_experiment(self, name: str, artifact_location: str | None = None) -> str:
        self._note("create_experiment", artifact_location)
        self.experiments.add(name)
        return "1"

    def set_experiment(self, name: str) -> None:
        self._note("set_experiment", name)

    @contextmanager
    def start_run(self, run_name: str) -> Iterator[Any]:
        self._note("start_run", run_name)
        yield SimpleNamespace(info=SimpleNamespace(run_id="run-1"))

    def log_params(self, params: dict[str, str]) -> None:
        self._note("log_params", params)

    def log_metrics(self, metrics: dict[str, float]) -> None:
        self._note("log_metrics", metrics)

    def set_tags(self, tags: dict[str, str]) -> None:
        self._note("set_tags", tags)

    def log_artifact(self, path: str) -> None:
        self._note("log_artifact", path)


class FakeCredential:
    def __init__(self) -> None:
        self.scopes: list[str] = []

    def get_token(self, scope: str) -> Any:
        self.scopes.append(scope)
        return SimpleNamespace(token=f"tok-{len(self.scopes)}")


def _settings(**llmops: str) -> Settings:
    # Explícito: no depende de LLMOPS__* del shell de quien ejecuta.
    return Settings(llmops=LlmopsSettings(**llmops))


@pytest.mark.parametrize(
    "uri",
    [
        AZUREML_URI,
        AZUREML_URI.replace("/v1.0", "/v2.0"),
        f"https://swedencentral.api.azureml.ms/mlflow/v1.0{WORKSPACE}",
    ],
)
def test_the_azureml_uri_becomes_the_mlflow_rest_api_of_the_workspace(uri: str) -> None:
    assert azureml_rest_uri(uri) == f"https://swedencentral.api.azureml.ms/mlflow/v2.0{WORKSPACE}"


@pytest.mark.parametrize("uri", ["", "azureml://x/mlflow/v1.0/subscriptions/s", "sqlite:///x.db"])
def test_anything_else_is_not_an_azureml_workspace(uri: str) -> None:
    with pytest.raises(ValueError, match="no es la URI de MLflow"):
        azureml_rest_uri(uri)


def test_azureml_logs_with_a_fresh_token_and_the_report_path_as_a_parameter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MLFLOW_TRACKING_TOKEN", raising=False)
    report = tmp_path / "informe.md"
    report.write_text("# informe\n", encoding="utf-8")
    api, credential = FakeMlflow(), FakeCredential()
    tracker = MlflowExperimentTracker.for_azureml(
        _settings(azureml_mlflow_uri=AZUREML_URI), api=api, credential=credential
    )

    assert tracker.log_run(_run(report)) == "run-1"
    assert tracker.log_run(_run(report)) == "run-1"

    assert api.uri == azureml_rest_uri(AZUREML_URI)
    assert credential.scopes == [AZUREML_TOKEN_SCOPE] * 2  # un token nuevo por registro
    assert {token for _, _, token in api.calls} <= {"tok-1", "tok-2"}
    assert [c for c in api.calls if c[0] == "create_experiment"] == [
        ("create_experiment", None, "tok-1")
    ]
    [params] = [value for name, value, _ in api.calls if name == "log_params"][-1:]
    assert params["flavor"] == "native" and params["artifacts"].endswith("informe.md")
    assert not [c for c in api.calls if c[0] == "log_artifact"]  # sin plugin no se suben
    assert "MLFLOW_TRACKING_TOKEN" not in os.environ  # fuera del registro no queda nada


def test_the_bearer_context_restores_a_previous_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_TOKEN", "otro")
    with _bearer(FakeCredential()):
        assert os.environ["MLFLOW_TRACKING_TOKEN"] == "tok-1"
    assert os.environ["MLFLOW_TRACKING_TOKEN"] == "otro"


def test_azureml_needs_the_workspace_uri() -> None:
    with pytest.raises(ValueError, match="no es la URI de MLflow"):
        MlflowExperimentTracker.for_azureml(_settings(), api=FakeMlflow(), credential=object())


@pytest.mark.parametrize(
    "arn", ["", "arn:aws:sagemaker:eu-west-1:1:mlflow-tracking-server/x", "arn:aws:s3:::b"]
)
def test_sagemaker_needs_the_arn_of_an_mlflow_app(arn: str) -> None:
    with pytest.raises(ValueError, match="MLflow App"):
        MlflowExperimentTracker.for_sagemaker(_settings(sagemaker_mlflow_arn=arn), api=FakeMlflow())


@needs_llmops
def test_sagemaker_uses_the_arn_and_the_bedrock_profile_session(tmp_path: Path) -> None:
    from sagemaker_mlflow.session import _get_current_session

    report = tmp_path / "informe.md"
    report.write_text("# informe\n", encoding="utf-8")
    seen: list[Any] = []

    class SessionSpy(FakeMlflow):
        def log_params(self, params: dict[str, str]) -> None:
            seen.append(_get_current_session())
            super().log_params(params)

    api = SessionSpy()
    tracker = MlflowExperimentTracker.for_sagemaker(
        _settings(sagemaker_mlflow_arn=APP_ARN), api=api
    )
    tracker.log_run(_run(report))

    assert api.uri == APP_ARN
    [session] = seen
    assert session is not None and session.region_name == "eu-west-1"
    assert _get_current_session() is None  # la sesión solo vale durante el registro
    # Sin subida: MLflow subiría a S3 con la sesión por defecto, no con la del plugin.
    assert not [c for c in api.calls if c[0] == "log_artifact"]
    [params] = [c[1] for c in api.calls if c[0] == "log_params"]
    assert "informe.md" in params["artifacts"]


# ---------- MLflow real contra un servidor REST local (extra llmops) ----------


class _MlflowApi(BaseHTTPRequestHandler):
    """Lo justo de la API REST de MLflow para crear un experimento y registrar un run."""

    requests: list[dict[str, Any]]
    experiments: dict[str, str]

    def log_message(self, *args: Any) -> None:  # sin ruido en la salida de pytest
        pass

    def _reply(self, status: int, body: dict[str, Any]) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _handle(self) -> None:
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.requests.append({"method": self.command, "path": url.path, "headers": self.headers})
        endpoint = url.path.split("/api/2.0/mlflow/")[-1]
        experiment = {"experiment_id": "1", "lifecycle_stage": "active"}
        info = {
            "run_id": "run-1",
            "experiment_id": "1",
            "status": "RUNNING",
            "lifecycle_stage": "active",
            "start_time": 0,
            "artifact_uri": "",
        }
        if endpoint == "experiments/get-by-name":
            name = parse_qs(url.query)["experiment_name"][0]
            if name not in self.experiments:
                self._reply(404, {"error_code": "RESOURCE_DOES_NOT_EXIST", "message": name})
                return
            self._reply(200, {"experiment": {**experiment, "name": name}})
        elif endpoint == "experiments/create":
            self.experiments[body["name"]] = "1"
            self._reply(200, {"experiment_id": "1"})
        elif endpoint == "runs/create":
            self._reply(200, {"run": {"info": info, "data": {}}})
        elif endpoint == "runs/update":
            self._reply(200, {"run_info": {**info, "status": body.get("status", "FINISHED")}})
        elif endpoint == "runs/get":
            self._reply(200, {"run": {"info": info, "data": {}}})
        else:  # log-batch, set-tag y el resto: aceptados sin más
            self._reply(200, {})

    # Nombres que impone `BaseHTTPRequestHandler` (do_<MÉTODO>).
    do_GET = _handle  # noqa: N815
    do_POST = _handle  # noqa: N815
    do_PATCH = _handle  # noqa: N815


@pytest.fixture
def mlflow_api() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    requests: list[dict[str, Any]] = []
    # Una subclase por test: las peticiones y los experimentos no se comparten entre tests.
    handler = type("Handler", (_MlflowApi,), {"requests": requests, "experiments": {}})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", requests
    finally:
        server.shutdown()


def _endpoints(requests: list[dict[str, Any]]) -> list[str]:
    return [r["path"].split("/api/2.0/mlflow/")[-1] for r in requests]


@needs_llmops
def test_real_mlflow_calls_the_azureml_workspace_path_with_the_bearer_token(
    mlflow_api: tuple[str, list[dict[str, Any]]], tmp_path: Path
) -> None:
    host, requests = mlflow_api
    report = tmp_path / "informe.md"
    report.write_text("# informe\n", encoding="utf-8")
    credential = FakeCredential()
    # La URI que daría `for_azureml`, pero en HTTP contra el servidor local.
    uri = f"{host}/mlflow/v2.0{WORKSPACE}"
    tracker = MlflowExperimentTracker(uri, upload_artifacts=False, auth=lambda: _bearer(credential))

    assert tracker.log_run(_run(report)) == "run-1"

    assert requests, "MLflow no llamó al servidor"
    assert all(r["path"].startswith(f"/mlflow/v2.0{WORKSPACE}/api/2.0/mlflow/") for r in requests)
    assert all(r["headers"]["Authorization"] == "Bearer tok-1" for r in requests)
    endpoints = _endpoints(requests)
    assert "experiments/create" in endpoints and "runs/create" in endpoints
    assert endpoints[-1] == "runs/update"  # el run se cierra


@needs_llmops
def test_real_sagemaker_plugin_signs_with_sigv4_for_the_mlflow_app(
    mlflow_api: tuple[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    import boto3
    from sagemaker_mlflow import use_session

    host, requests = mlflow_api
    # El plugin manda a https://<región>.experiments.sagemaker.aws; aquí, al servidor local.
    monkeypatch.setenv("SAGEMAKER_MLFLOW_CUSTOM_ENDPOINT", host)
    session = boto3.Session(
        aws_access_key_id="AKIDEXAMPLE", aws_secret_access_key="x", region_name="eu-west-1"
    )
    tracker = MlflowExperimentTracker(APP_ARN, auth=lambda: use_session(session))
    run = ExperimentRun("harness-on-vs-off", "control", {"flavor": "native"}, {"p": 1.0})

    assert tracker.log_run(run) == "run-1"

    assert requests and all(
        r["headers"]["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
        and "/eu-west-1/sagemaker/aws4_request" in r["headers"]["Authorization"]
        and r["headers"]["x-sm-mlflow-app-arn"] == APP_ARN
        for r in requests
    )
    assert "runs/create" in _endpoints(requests)
