"""Registros de experimentos (fase 12.7): JSONL local (por defecto, la CI) y MLflow (extra).

- `JsonlExperimentTracker`: una línea por run en `<dir>/<experimento>.jsonl`. Sin servidor ni
  dependencias; se compara con `jq` o pandas.
- `MlflowExperimentTracker`: el mismo run en MLflow (extra `llmops`), con `sqlite` local y la UI
  con `mlflow ui --backend-store-uri sqlite:///.mlflow/mlflow.db`. En la nube (12.P3), el mismo
  adaptador contra MLflow gestionado: la URI y la autenticación cambian, el run no.
  - SageMaker: la URI es el ARN de la MLflow App serverless y el plugin `sagemaker-mlflow` firma
    cada petición con SigV4 (`for_sagemaker`).
  - Azure ML: sin el plugin `azureml-mlflow` (fija `azure-storage-blob<=12.27.1` y
    `mlflow-skinny<=3.18`). Lo que hace su `AzureMLRestStore` es el `RestStore` estándar de
    MLflow contra `https://<región>.api.azureml.ms/mlflow/v2.0/<ámbito del workspace>` con un
    token de Entra ID para ARM; aquí se hace igual (`for_azureml`). Sin plugin no se pueden
    subir artefactos (`azureml://`): van como parámetro, como en Vertex.
- `VertexExperimentTracker` (12.G5): el mismo run en Vertex AI Experiments, el registro de
  experimentos de GCP, que no habla MLflow. Ver la clase.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

from genaipocs_core.ports.experiments import ExperimentRun

if TYPE_CHECKING:
    from genaipocs_core.config import Settings


class JsonlExperimentTracker:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def log_run(self, run: ExperimentRun) -> str:
        self._directory.mkdir(parents=True, exist_ok=True)
        run_id = uuid.uuid4().hex
        record = {
            "run_id": run_id,
            "experiment": run.experiment,
            "name": run.name,
            "logged_at": datetime.now(UTC).isoformat(),
            "params": dict(run.params),
            "metrics": dict(run.metrics),
            "tags": dict(run.tags),
            "artifacts": [str(p) for p in run.artifacts],
        }
        path = self._directory / f"{run.experiment}.jsonl"
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return run_id


def _repo_path(path: Path) -> str:
    """Ruta relativa al directorio de trabajo: la absoluta enseñaría el equipo de quien lanza."""
    try:
        return path.resolve().relative_to(Path.cwd()).as_posix()
    except ValueError:
        return path.name


Auth = Callable[[], AbstractContextManager[object]]

# Ámbito del token de Entra ID que pide el plugin de Azure ML (el de ARM, no el de ml.azure.com).
AZUREML_TOKEN_SCOPE = "https://management.azure.com/.default"
_AZUREML_URI = re.compile(
    r"(?:azureml|https)://(?P<host>[^/]+)/mlflow/v[12]\.0"
    r"(?P<scope>/subscriptions/[^/]+/resourceGroups/[^/]+"
    r"/providers/Microsoft\.MachineLearningServices/workspaces/[^/?]+)",
    re.IGNORECASE,
)


def azureml_rest_uri(uri: str) -> str:
    """La URI `azureml://` del workspace pasada a la de la API REST de MLflow (v2.0, HTTPS)."""
    match = _AZUREML_URI.match(uri.strip())
    if not match:
        raise ValueError(f"{uri!r} no es la URI de MLflow de un workspace de Azure ML")
    return f"https://{match['host']}/mlflow/v2.0{match['scope']}"


class MlflowExperimentTracker:
    """El mismo run en cualquier MLflow. `api` es el módulo `mlflow` (o el doble de los tests);
    `auth`, un contexto que envuelve las llamadas (credenciales de la nube); con
    `upload_artifacts=False`, las rutas de los informes van como parámetro `artifacts`."""

    def __init__(
        self,
        tracking_uri: str,
        *,
        artifact_location: str | None = None,
        upload_artifacts: bool = True,
        auth: Auth | None = None,
        api: Any = None,
    ) -> None:
        if api is None:
            import mlflow

            api = mlflow
        self._mlflow = api
        self._artifact_location = artifact_location
        self._upload_artifacts = upload_artifacts
        self._auth: Auth = auth or nullcontext
        api.set_tracking_uri(tracking_uri)

    @classmethod
    def for_sagemaker(cls, settings: Settings, *, api: Any = None) -> Self:
        """MLflow App serverless de SageMaker: la URI es su ARN y el plugin firma con SigV4 con
        la sesión de `BEDROCK__PROFILE` (`use_session`, solo durante el registro).

        Sin subir artefactos, como en Azure ML y Vertex: MLflow los sube a S3 con su propio
        `boto3.client("s3")` (sesión por defecto, cacheado), que no ve la sesión del plugin.
        Con otro perfil, el run iría a la App con uno y el informe a S3 con otro."""
        arn = settings.llmops.sagemaker_mlflow_arn
        if not arn.startswith("arn:aws:sagemaker:") or ":mlflow-app/" not in arn:
            raise ValueError("LLMOPS__SAGEMAKER_MLFLOW_ARN no es el ARN de una MLflow App")
        import boto3
        from sagemaker_mlflow import use_session

        region = arn.split(":")[3]
        session = boto3.Session(profile_name=settings.bedrock.profile or None, region_name=region)
        return cls(arn, upload_artifacts=False, auth=lambda: use_session(session), api=api)

    @classmethod
    def for_azureml(cls, settings: Settings, *, api: Any = None, credential: Any = None) -> Self:
        """Workspace de Azure ML sin plugin: URI REST y token de Entra ID en cada registro."""
        uri = azureml_rest_uri(settings.llmops.azureml_mlflow_uri)
        if credential is None:
            from azure.identity import DefaultAzureCredential

            credential = DefaultAzureCredential()
        return cls(uri, upload_artifacts=False, auth=lambda: _bearer(credential), api=api)

    def log_run(self, run: ExperimentRun) -> str:
        mlflow = self._mlflow
        params = dict(run.params)
        if run.artifacts and not self._upload_artifacts:
            params["artifacts"] = ", ".join(_repo_path(path) for path in run.artifacts)
        with self._auth():
            if mlflow.get_experiment_by_name(run.experiment) is None:
                mlflow.create_experiment(run.experiment, artifact_location=self._artifact_location)
            mlflow.set_experiment(run.experiment)
            with mlflow.start_run(run_name=run.name) as active:
                mlflow.log_params(params)
                mlflow.log_metrics(dict(run.metrics))
                mlflow.set_tags(dict(run.tags))
                if self._upload_artifacts:
                    for artifact in run.artifacts:
                        mlflow.log_artifact(str(artifact))
                return str(active.info.run_id)


@contextmanager
def _bearer(credential: Any) -> Iterator[None]:
    """`MLFLOW_TRACKING_TOKEN` con un token recién pedido, solo mientras se registra el run:
    MLflow lo lee en cada petición, y fuera del bloque se restaura el valor anterior."""
    token = credential.get_token(AZUREML_TOKEN_SCOPE).token
    previous = os.environ.get("MLFLOW_TRACKING_TOKEN")
    os.environ["MLFLOW_TRACKING_TOKEN"] = token
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("MLFLOW_TRACKING_TOKEN", None)
        else:
            os.environ["MLFLOW_TRACKING_TOKEN"] = previous


def vertex_id(name: str) -> str:
    """Vertex exige ids `[a-z0-9][a-z0-9-]*`: minúsculas y el resto, guiones."""
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    if not slug:
        raise ValueError(f"{name!r} no deja nada válido como id de Vertex")
    return slug


class VertexExperimentTracker:
    """Vertex AI Experiments (12.G5) con la API de objetos de `google.cloud.aiplatform`.

    - `Experiment.get_or_create` y `ExperimentRun.create` reciben proyecto, región y
      credenciales en cada llamada: sin `aiplatform.init` ni el run «activo» global del SDK, que
      se pisarían con otro uso de `aiplatform` en el mismo proceso.
    - El id del run es `<experimento>-<run>` y debe ser único: el nombre de la variante
      (`control`, `tratamiento`) se repite en cada ejecución, así que lleva un sufijo aleatorio.
    - Sin *tags*: van como parámetros `tag.<clave>`. Los artefactos, como parámetro con sus rutas
      relativas (subirlos a GCS tendría coste, igual que el MLflow gestionado guarda los suyos).
    """

    def __init__(
        self,
        api: Any,
        *,
        project: str,
        location: str,
        credentials: Any = None,
    ) -> None:
        # `api` es el módulo `google.cloud.aiplatform` (o el doble de los tests): solo se usan
        # `Experiment.get_or_create` y `ExperimentRun.create`.
        self._api = api
        self._scope: dict[str, Any] = {
            "project": project,
            "location": location,
            "credentials": credentials,
        }

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        gcp = settings.gcp
        if not gcp.project:
            raise ValueError("Falta GCP__PROJECT")
        from google.cloud import aiplatform

        from genaipocs_core.adapters.gcp_auth import gcp_credentials

        return cls(
            aiplatform, project=gcp.project, location=gcp.region, credentials=gcp_credentials(gcp)
        )

    def log_run(self, run: ExperimentRun) -> str:
        experiment = self._api.Experiment.get_or_create(
            vertex_id(run.experiment),
            description=f"A/B de Genaipocs: {run.experiment}",
            **self._scope,
        )
        name = f"{vertex_id(run.name)}-{uuid.uuid4().hex[:8]}"
        active = self._api.ExperimentRun.create(name, experiment=experiment, **self._scope)
        params: dict[str, str] = dict(run.params)
        params |= {f"tag.{key}": value for key, value in run.tags.items()}
        if run.artifacts:
            params["artifacts"] = ", ".join(_repo_path(path) for path in run.artifacts)
        active.log_params(params)
        active.log_metrics(dict(run.metrics))
        # Sin esto, el run se queda RUNNING en la consola.
        active.end_run()
        return name
