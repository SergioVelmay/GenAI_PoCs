"""Adaptadores de AWS del barrido (fase 13.3), con `SWEEPER__CLOUD=aws`.

- `TaggingInventory`: lista con la Resource Groups Tagging API (`GetResources`) lo etiquetado con
  `project` y `environment` del proyecto y borra por ARN con la API de cada servicio. AWS no tiene
  un `DELETE` genérico como ARM: la tabla `_DELETERS` dice cómo se borra cada tipo, y la política
  IAM de la Lambda solo lo permite sobre recursos con `layer = ephemeral` (`sweeper.tf`). Un tipo
  que no está en la tabla no se borra: queda como rechazado en el informe, para añadirlo.
- `BudgetsReader`: gasto real / tope del presupuesto `monthly` (`DescribeBudget`), en bruto.
- `handler`: entrada de la Lambda. La despiertan EventBridge Scheduler (cada hora) y el aviso del
  presupuesto por SNS; en los dos casos vuelve a leer el gasto, el mensaje no se interpreta.

Ajustes propios (`SWEEPER__AWS_*`, con `config.setting`): `AWS_BUDGET_NAME` (obligatorio),
`AWS_PROJECT` y `AWS_ENVIRONMENT` (los de `default_tags`), `AWS_REGION` (opcional: en Lambda la
pone el runtime) y `AWS_ACCOUNT_ID` (opcional: si falta, STS). Sin feature flags: `SWEEPER__APPLY`
manda.

`boto3` lo trae el runtime de Lambda y, en el monorepo, `genaipocs_core`; los clientes se tipan
como `Any` porque los stubs del repo solo cubren los servicios del núcleo.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from cloud_sweeper.config import SweeperConfig
from cloud_sweeper.policy import CloudResource
from cloud_sweeper.ports import DeleteRefusedError, SweepPorts

logger = logging.getLogger(__name__)

ClientFactory = Callable[[str], Any]
_ACCOUNT = re.compile(r"\b\d{12}\b")
_ARN = re.compile(r"arn:[^:]+:(?P<service>[^:]+):[^:]*:[^:]*:(?P<resource>.+)")


def mask(text: str) -> str:
    """Sin IDs de cuenta en el log (el repo y sus logs son públicos)."""
    return _ACCOUNT.sub("<cuenta>", text)


@dataclass(frozen=True, slots=True)
class Arn:
    service: str
    kind: str  # tipo dentro del servicio: cluster, db, service, nodegroup...
    path: tuple[str, ...]  # el resto del recurso, partido por "/" o ":"
    arn: str

    @classmethod
    def parse(cls, arn: str) -> Arn:
        match = _ARN.fullmatch(arn)
        if match is None:
            raise ValueError(f"ARN no reconocido: {mask(arn)}")
        parts = tuple(re.split(r"[:/]", match["resource"]))
        return cls(service=match["service"], kind=parts[0], path=parts[1:], arn=arn)

    @property
    def type(self) -> str:
        return f"{self.service}:{self.kind}"

    @property
    def name(self) -> str:
        """Nombre legible para el informe, sin cuenta ni región."""
        if self.service in ("kafka", "elasticloadbalancing") and len(self.path) >= 2:
            # kafka: cluster/<nombre>/<uuid>; ELB: loadbalancer/app/<nombre>/<id>
            return self.path[-2]
        if self.type == "eks:nodegroup" and len(self.path) >= 2:
            return f"{self.path[0]}/{self.path[1]}"
        return self.path[-1] if self.path else self.kind


Deleter = Callable[[ClientFactory, Arn], None]


def _rds_cluster(clients: ClientFactory, arn: Arn) -> None:
    # Efímero: sin instantánea final (seguiría cobrando) ni copias automáticas.
    clients("rds").delete_db_cluster(
        DBClusterIdentifier=arn.path[-1], SkipFinalSnapshot=True, DeleteAutomatedBackups=True
    )


def _rds_instance(clients: ClientFactory, arn: Arn) -> None:
    # En Aurora las copias son del clúster: aquí solo se evita la instantánea final.
    clients("rds").delete_db_instance(DBInstanceIdentifier=arn.path[-1], SkipFinalSnapshot=True)


def _kafka_cluster(clients: ClientFactory, arn: Arn) -> None:
    clients("kafka").delete_cluster(ClusterArn=arn.arn)


def _ecs_service(clients: ClientFactory, arn: Arn) -> None:
    # service/<clúster>/<servicio>; force: lo borra aunque tenga tareas en marcha.
    cluster, service = arn.path[0], arn.path[-1]
    clients("ecs").delete_service(cluster=cluster, service=service, force=True)


def _ecs_cluster(clients: ClientFactory, arn: Arn) -> None:
    clients("ecs").delete_cluster(cluster=arn.path[-1])


def _eks_nodegroup(clients: ClientFactory, arn: Arn) -> None:
    clients("eks").delete_nodegroup(clusterName=arn.path[0], nodegroupName=arn.path[1])


def _eks_cluster(clients: ClientFactory, arn: Arn) -> None:
    clients("eks").delete_cluster(name=arn.path[-1])


def _load_balancer(clients: ClientFactory, arn: Arn) -> None:
    clients("elbv2").delete_load_balancer(LoadBalancerArn=arn.arn)


def _nat_gateway(clients: ClientFactory, arn: Arn) -> None:
    clients("ec2").delete_nat_gateway(NatGatewayId=arn.path[-1])


def _elastic_ip(clients: ClientFactory, arn: Arn) -> None:
    clients("ec2").release_address(AllocationId=arn.path[-1])


def _agentcore_runtime(clients: ClientFactory, arn: Arn) -> None:
    clients("bedrock-agentcore-control").delete_agent_runtime(agentRuntimeId=arn.path[-1])


# Cada tipo, con su acción IAM en `local.sweeper_delete_actions` de sweeper.tf (lo comprueba
# test_sweeper_aws.py). Lo que depende de otro (instancias de Aurora, nodos de EKS) lo rechaza la
# nube hasta que el otro desaparece: se reintenta en la siguiente pasada o la siguiente hora.
_DELETERS: dict[str, tuple[Deleter, str]] = {
    "rds:cluster": (_rds_cluster, "rds:DeleteDBCluster"),
    "rds:db": (_rds_instance, "rds:DeleteDBInstance"),
    "kafka:cluster": (_kafka_cluster, "kafka:DeleteCluster"),
    "ecs:service": (_ecs_service, "ecs:DeleteService"),
    "ecs:cluster": (_ecs_cluster, "ecs:DeleteCluster"),
    "eks:nodegroup": (_eks_nodegroup, "eks:DeleteNodegroup"),
    "eks:cluster": (_eks_cluster, "eks:DeleteCluster"),
    "elasticloadbalancing:loadbalancer": (
        _load_balancer,
        "elasticloadbalancing:DeleteLoadBalancer",
    ),
    "ec2:natgateway": (_nat_gateway, "ec2:DeleteNatGateway"),
    "ec2:elastic-ip": (_elastic_ip, "ec2:ReleaseAddress"),
    "bedrock-agentcore:runtime": (_agentcore_runtime, "bedrock-agentcore:DeleteAgentRuntime"),
}


def delete_actions() -> set[str]:
    """Acciones IAM que necesita el barrido para borrar todo lo que sabe borrar."""
    return {action for _, action in _DELETERS.values()}


def _error_code(error: Exception) -> str | None:
    response = getattr(error, "response", None)
    if isinstance(response, Mapping):
        code = response.get("Error", {}).get("Code")
        return str(code) if code else None
    return None


class TaggingInventory:
    def __init__(self, *, clients: ClientFactory, tag_filters: Mapping[str, str]) -> None:
        self._clients = clients
        self._filters = [{"Key": k, "Values": [v]} for k, v in tag_filters.items()]

    def list_resources(self) -> list[CloudResource]:
        paginator = self._clients("resourcegroupstaggingapi").get_paginator("get_resources")
        resources: list[CloudResource] = []
        for page in paginator.paginate(TagFilters=self._filters):
            for item in page.get("ResourceTagMappingList", []):
                arn = Arn.parse(item["ResourceARN"])
                tags = {t["Key"]: t["Value"] for t in item.get("Tags", [])}
                resources.append(CloudResource(id=arn.arn, name=arn.name, type=arn.type, tags=tags))
        return resources

    def delete(self, resource: CloudResource) -> None:
        arn = Arn.parse(resource.id)
        entry = _DELETERS.get(arn.type)
        if entry is None:
            raise DeleteRefusedError(f"tipo sin borrado conocido: {arn.type}")
        deleter, _ = entry
        try:
            deleter(self._clients, arn)
        except Exception as error:
            code = _error_code(error)
            if code is None:
                raise
            if "NotFound" in code:
                return  # ya no está: lo borró otra pasada o Terraform
            raise DeleteRefusedError(mask(f"{code}: {error}")[:300]) from error


class BudgetsReader:
    def __init__(self, *, clients: ClientFactory, budget_name: str, account_id: str) -> None:
        self._clients = clients
        self._budget_name = budget_name
        self._account_id = account_id

    def spend_ratio(self) -> float | None:
        try:
            response = self._clients("budgets").describe_budget(
                AccountId=self._account_id, BudgetName=self._budget_name
            )
        except Exception as error:
            if _error_code(error) == "NotFoundException":
                return None
            raise
        budget = response["Budget"]
        limit = float(budget["BudgetLimit"]["Amount"])
        spent = float(
            (budget.get("CalculatedSpend") or {}).get("ActualSpend", {}).get("Amount", 0.0)
        )
        return spent / limit if limit > 0 else None


def boto3_clients(region: str | None) -> ClientFactory:
    import boto3

    session = boto3.session.Session(region_name=region or None)
    cache: dict[str, Any] = {}

    def client(service: str) -> Any:
        if service not in cache:
            cache[service] = session.client(service)  # type: ignore[call-overload]
        return cache[service]

    return client


def build_ports(config: SweeperConfig, clients: ClientFactory | None = None) -> SweepPorts:
    """Puertos de AWS para `runner.run_from_env` (`SWEEPER__CLOUD=aws`)."""
    clients = clients or boto3_clients(config.setting("AWS_REGION", ""))
    account_id = config.setting("AWS_ACCOUNT_ID", "") or str(
        clients("sts").get_caller_identity()["Account"]
    )
    inventory = TaggingInventory(
        clients=clients,
        tag_filters={
            "project": config.setting("AWS_PROJECT", "genaipocs"),
            "environment": config.setting("AWS_ENVIRONMENT", "dev"),
        },
    )
    budget = BudgetsReader(
        clients=clients, budget_name=config.setting("AWS_BUDGET_NAME"), account_id=account_id
    )
    return SweepPorts(inventory, budget)


def handler(event: Mapping[str, Any], context: object) -> dict[str, object]:
    """Entrada de la Lambda: una pasada del barrido y el resumen en el log (sin IDs)."""
    from cloud_sweeper.runner import run_from_env

    logging.getLogger().setLevel(logging.INFO)
    source = "sns" if event.get("Records") else str(event.get("source", "scheduler"))
    report = run_from_env(os.environ)
    summary = {"trigger": source, **report.summary()}
    logger.info("sweeper: %s", json.dumps(summary, ensure_ascii=False))
    return summary
