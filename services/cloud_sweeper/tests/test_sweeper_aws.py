"""Adaptador de AWS del barrido (fase 13.3) con clientes falsos: sin red, sin cuenta y sin coste."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

from cloud_sweeper import aws
from cloud_sweeper.aws import Arn, BudgetsReader, TaggingInventory
from cloud_sweeper.config import PREFIX
from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import DeleteRefusedError
from cloud_sweeper.runner import run_from_env

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
ACCOUNT = "123456789012"
APP_DIR = Path(__file__).resolve().parents[1]
TERRAFORM_DIR = APP_DIR.parents[1] / "infra" / "terraform" / "aws"
SWEEPER_TF = (TERRAFORM_DIR / "sweeper.tf").read_text(encoding="utf-8")
AWS_PY = (APP_DIR / "src" / "cloud_sweeper" / "aws.py").read_text(encoding="utf-8")


def _arn(service: str, resource: str) -> str:
    return f"arn:aws:{service}:eu-north-1:{ACCOUNT}:{resource}"


RDS_CLUSTER = _arn("rds", "cluster:genaipocs-dev-vector-db")
RDS_INSTANCE = _arn("rds", "db:genaipocs-dev-vector-db-1")
MSK = _arn("kafka", "cluster/genaipocs-dev-log/0b1c2d3e-aaaa-bbbb-cccc-1234567890ab-s1")
QUEUE = _arn("sqs", "knowledge-documents")


def _error(code: str, operation: str = "Delete") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": f"{code} en {ACCOUNT}"}}, operation)


class FakeService:
    """Un cliente de boto3: guarda las llamadas y responde o falla según lo configurado."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.responses: dict[str, Any] = {}
        self.pages: list[dict[str, Any]] = []

    def get_paginator(self, name: str) -> FakeService:
        self.calls.append((f"paginator:{name}", {}))
        return self

    def paginate(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.calls.append(("paginate", kwargs))
        return self.pages

    def __getattr__(self, name: str) -> Any:
        def call(**kwargs: Any) -> Any:
            self.calls.append((name, kwargs))
            result = self.responses.get(name)
            if isinstance(result, Exception):
                raise result
            return result

        return call


class FakeClients:
    def __init__(self) -> None:
        self.services: dict[str, FakeService] = {}

    def __call__(self, service: str) -> FakeService:
        return self.services.setdefault(service, FakeService())


def _mapping(arn: str, **tags: str) -> dict[str, Any]:
    return {"ResourceARN": arn, "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}


# ---------- ARN ----------


@pytest.mark.parametrize(
    ("arn", "type_", "name"),
    [
        (RDS_CLUSTER, "rds:cluster", "genaipocs-dev-vector-db"),
        (RDS_INSTANCE, "rds:db", "genaipocs-dev-vector-db-1"),
        (MSK, "kafka:cluster", "genaipocs-dev-log"),
        (_arn("ecs", "service/workers/triage"), "ecs:service", "triage"),
        (_arn("eks", "nodegroup/main/ng-1/uuid"), "eks:nodegroup", "main/ng-1"),
        (
            _arn("elasticloadbalancing", "loadbalancer/app/edge/50dc6c495c0c9188"),
            "elasticloadbalancing:loadbalancer",
            "edge",
        ),
        (_arn("ec2", "natgateway/nat-0123"), "ec2:natgateway", "nat-0123"),
        (QUEUE, "sqs:knowledge-documents", "knowledge-documents"),
    ],
)
def test_arn_type_and_readable_name(arn: str, type_: str, name: str) -> None:
    parsed = Arn.parse(arn)

    assert (parsed.type, parsed.name) == (type_, name)
    assert ACCOUNT not in parsed.name


def test_unknown_arn_is_rejected_without_the_account() -> None:
    with pytest.raises(ValueError, match="<cuenta>") as error:
        Arn.parse(f"no-es-un-arn-{ACCOUNT}")
    assert ACCOUNT not in str(error.value)


# ---------- Inventario ----------


def test_lists_only_the_project_resources_with_their_tags() -> None:
    clients = FakeClients()
    clients("resourcegroupstaggingapi").pages = [
        {"ResourceTagMappingList": [_mapping(RDS_CLUSTER, layer="ephemeral")]},
        {"ResourceTagMappingList": [_mapping(QUEUE, layer="base")]},
    ]
    inventory = TaggingInventory(
        clients=clients, tag_filters={"project": "genaipocs", "environment": "dev"}
    )

    resources = inventory.list_resources()

    assert [(r.name, r.type, dict(r.tags)) for r in resources] == [
        ("genaipocs-dev-vector-db", "rds:cluster", {"layer": "ephemeral"}),
        ("knowledge-documents", "sqs:knowledge-documents", {"layer": "base"}),
    ]
    _, kwargs = clients("resourcegroupstaggingapi").calls[-1]
    assert kwargs == {
        "TagFilters": [
            {"Key": "project", "Values": ["genaipocs"]},
            {"Key": "environment", "Values": ["dev"]},
        ]
    }


def _resource(arn: str) -> CloudResource:
    parsed = Arn.parse(arn)
    return CloudResource(id=arn, name=parsed.name, type=parsed.type, tags={"layer": "ephemeral"})


def test_aurora_is_deleted_without_final_snapshot() -> None:
    clients = FakeClients()
    inventory = TaggingInventory(clients=clients, tag_filters={})

    inventory.delete(_resource(RDS_CLUSTER))
    inventory.delete(_resource(RDS_INSTANCE))

    assert clients("rds").calls == [
        (
            "delete_db_cluster",
            {
                "DBClusterIdentifier": "genaipocs-dev-vector-db",
                "SkipFinalSnapshot": True,
                "DeleteAutomatedBackups": True,
            },
        ),
        (
            "delete_db_instance",
            {"DBInstanceIdentifier": "genaipocs-dev-vector-db-1", "SkipFinalSnapshot": True},
        ),
    ]


def test_msk_is_deleted_by_its_arn() -> None:
    clients = FakeClients()

    TaggingInventory(clients=clients, tag_filters={}).delete(_resource(MSK))

    assert clients("kafka").calls == [("delete_cluster", {"ClusterArn": MSK})]


def test_dependency_errors_are_retried_and_not_found_counts_as_deleted() -> None:
    clients = FakeClients()
    inventory = TaggingInventory(clients=clients, tag_filters={})
    clients("rds").responses["delete_db_cluster"] = _error("InvalidDBClusterStateFault")

    with pytest.raises(DeleteRefusedError) as refused:
        inventory.delete(_resource(RDS_CLUSTER))
    assert "InvalidDBClusterStateFault" in str(refused.value)
    assert ACCOUNT not in str(refused.value)

    clients("rds").responses["delete_db_cluster"] = _error("DBClusterNotFoundFault")
    inventory.delete(_resource(RDS_CLUSTER))  # ya no está: sin error


def test_a_type_without_deleter_is_refused_not_guessed() -> None:
    inventory = TaggingInventory(clients=FakeClients(), tag_filters={})

    with pytest.raises(DeleteRefusedError, match="sin borrado conocido: sqs:"):
        inventory.delete(_resource(QUEUE))


# ---------- Presupuesto ----------


def _budget(limit: str, actual: str | None) -> dict[str, Any]:
    budget: dict[str, Any] = {"BudgetLimit": {"Amount": limit, "Unit": "USD"}}
    if actual is not None:
        budget["CalculatedSpend"] = {"ActualSpend": {"Amount": actual, "Unit": "USD"}}
    return {"Budget": budget}


def test_spend_ratio_of_the_monthly_budget() -> None:
    clients = FakeClients()
    clients("budgets").responses["describe_budget"] = _budget("35.16", "8.79")
    reader = BudgetsReader(clients=clients, budget_name="genaipocs-dev-monthly", account_id=ACCOUNT)

    assert reader.spend_ratio() == pytest.approx(0.25)
    assert clients("budgets").calls == [
        ("describe_budget", {"AccountId": ACCOUNT, "BudgetName": "genaipocs-dev-monthly"})
    ]


def test_budget_without_spend_or_missing() -> None:
    clients = FakeClients()
    reader = BudgetsReader(clients=clients, budget_name="x", account_id=ACCOUNT)

    clients("budgets").responses["describe_budget"] = _budget("35.16", None)
    assert reader.spend_ratio() == 0.0

    clients("budgets").responses["describe_budget"] = _error("NotFoundException")
    assert reader.spend_ratio() is None


# ---------- De punta a punta: run_from_env y la Lambda ----------

ENV = {
    "SWEEPER__CLOUD": "aws",
    "SWEEPER__AWS_BUDGET_NAME": "genaipocs-dev-monthly",
    "SWEEPER__APPLY": "true",
}


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> FakeClients:
    fake = FakeClients()
    fake("sts").responses["get_caller_identity"] = {"Account": ACCOUNT}
    fake("budgets").responses["describe_budget"] = _budget("35.16", "1.00")
    fake("resourcegroupstaggingapi").pages = [
        {
            "ResourceTagMappingList": [
                _mapping(RDS_CLUSTER, layer="ephemeral", expires_on="2026-12-20T09:00:00Z"),
                _mapping(MSK, layer="ephemeral", expires_on="2026-12-20T18:00:00Z"),
                _mapping(QUEUE, layer="base"),
            ]
        }
    ]
    monkeypatch.setattr(aws, "boto3_clients", lambda region: fake)
    return fake


def test_run_from_env_deletes_only_expired_ephemeral(clients: FakeClients) -> None:
    report = run_from_env(ENV, now=NOW, wait=lambda: None)

    assert report.deleted == ["genaipocs-dev-vector-db"]
    assert [name for name, _ in clients("rds").calls] == ["delete_db_cluster"]
    assert "kafka" not in clients.services
    assert report.summary()["reasons"] == {"caducado": 1, "vigente": 1, "base": 1}


def test_budget_over_the_threshold_takes_the_whole_ephemeral_layer(clients: FakeClients) -> None:
    clients("budgets").responses["describe_budget"] = _budget("35.16", "33.00")

    report = run_from_env(ENV, now=NOW, wait=lambda: None)

    assert sorted(report.deleted) == ["genaipocs-dev-log", "genaipocs-dev-vector-db"]
    assert report.budget_exceeded


def test_lambda_handler_logs_a_summary_without_ids(
    clients: FakeClients, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key, value in {**ENV, "SWEEPER__APPLY": "false"}.items():
        monkeypatch.setenv(key, value)

    summary = aws.handler({"Records": [{"EventSource": "aws:sns"}]}, None)

    assert summary["trigger"] == "sns"
    assert summary["apply"] is False
    assert "rds" not in clients.services  # simulacro: no borra
    assert ACCOUNT not in str(summary)


# ---------- Contrato con sweeper.tf ----------


def _tf_list(name: str) -> set[str]:
    block = re.search(rf"{name} = \[(.*?)\]", SWEEPER_TF, re.DOTALL)
    assert block is not None
    return set(re.findall(r'"([^"]+)"', block.group(1)))


def test_iam_allows_exactly_what_the_adapter_deletes() -> None:
    assert _tf_list("sweeper_delete_actions") == aws.delete_actions()


def test_iam_deletes_only_ephemeral_resources() -> None:
    assert '"aws:ResourceTag/layer" = "ephemeral"' in SWEEPER_TF


def test_every_required_setting_is_provisioned() -> None:
    # Los que tienen valor por defecto en el código (región, cuenta) no hace falta pasarlos.
    required = set(re.findall(r'config\.setting\("([A-Z_]+)"\)', AWS_PY))
    provisioned = set(re.findall(rf"^\s+{PREFIX}([A-Z_]+)\s+=", SWEEPER_TF, re.MULTILINE))
    assert required == {"AWS_BUDGET_NAME"}
    assert required | {"CLOUD", "KILL_RATIO", "APPLY", "AWS_PROJECT", "AWS_ENVIRONMENT"} == (
        provisioned
    )


def test_lambda_handler_path_exists() -> None:
    match = re.search(r'handler\s+= "([^"]+)"', SWEEPER_TF)
    assert match is not None
    module, _, function = match.group(1).rpartition(".")
    assert module == "cloud_sweeper.aws"
    assert callable(getattr(aws, function))


@pytest.mark.parametrize(
    ("tf_file", "resource"),
    [
        ("vector_db.tf", 'resource "aws_rds_cluster" "vector_db"'),
        ("vector_db.tf", 'resource "aws_rds_cluster_instance" "vector_db"'),
        ("event_log.tf", 'resource "aws_msk_serverless_cluster" "log"'),
    ],
)
def test_resources_that_cost_by_existing_carry_the_ephemeral_tags(
    tf_file: str, resource: str
) -> None:
    text = (TERRAFORM_DIR / tf_file).read_text(encoding="utf-8")
    body = text.split(resource, 1)[1].split("\n}\n", 1)[0]
    assert "tags = local.ephemeral_tags" in re.sub(r"\s+", " ", body)


def test_lambda_package_carries_only_the_aws_adapter(tmp_path: Path) -> None:
    import importlib.util
    import shutil

    spec = importlib.util.spec_from_file_location("build_lambda", APP_DIR / "build_lambda.py")
    assert spec is not None and spec.loader is not None
    build_lambda = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_lambda)

    src = APP_DIR / "src" / "cloud_sweeper"
    target = tmp_path / "cloud_sweeper"
    shutil.copytree(src, target, ignore=shutil.ignore_patterns(*build_lambda.APP_EXCLUDED))
    packaged = {p.name for p in target.glob("*.py")}

    assert {"aws.py", "runner.py", "sweep.py", "policy.py", "ports.py", "config.py"} <= packaged
    assert not {p for p in packaged if p.startswith(("azure", "gcp"))}
    assert "__main__.py" not in packaged
