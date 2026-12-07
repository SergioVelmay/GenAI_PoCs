"""Temas del log tipo Kafka (pasada 3.P7): `<tema>` y `<tema>.dlq` del indexer.

Event Hubs (`azurerm_eventhub`) y GCP Managed Kafka (`google_managed_kafka_topic`) los crea
Terraform, pero MSK Serverless no tiene API de temas (CreateTopic es solo para clústeres
provisionados): se crean con el protocolo Kafka (AdminClient), como haría `kafka-topics.sh`. El
script es idempotente: crea los que faltan y no toca los que ya existen.

Uso (desde la VPC: MSK Serverless es privado):
    uv run python scripts/provision_kafka_topics.py              # dry-run: qué crearía
    uv run python scripts/provision_kafka_topics.py --apply      # crea los que faltan

Requiere `KAFKA__*` apuntando al clúster (output `event_log` de infra/terraform/aws, con
`KAFKA__SECURITY_PROTOCOL=SASL_SSL`, `KAFKA__SASL_MECHANISM=OAUTHBEARER` y
`KAFKA__OAUTH_PROVIDER=aws`) y la política `event_log_admin` en la identidad.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

from genaipocs_core.adapters.kafka import client_config, dead_letter_topic
from genaipocs_core.config import get_settings

# Retención del log: hasta cuándo se puede releer (indexer.replay). La de Event Hubs Standard es
# como máximo 7 días; GCP y MSK admiten más.
RETENTION_MS = 7 * 24 * 3600 * 1000


@dataclass(frozen=True, slots=True)
class TopicSpec:
    name: str
    partitions: int


def indexer_topics(topic: str, partitions: int) -> list[TopicSpec]:
    """El tema de trabajo con sus particiones (paralelismo máximo) y una DLQ de una partición."""
    return [TopicSpec(topic, partitions), TopicSpec(dead_letter_topic(topic), 1)]


def missing(specs: list[TopicSpec], existing: set[str]) -> list[TopicSpec]:
    return [spec for spec in specs if spec.name not in existing]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--topic", default="knowledge.documents")
    parser.add_argument("--partitions", type=int, default=2)
    parser.add_argument("--apply", action="store_true", help="Crea los temas (sin él, dry-run).")
    args = parser.parse_args()

    settings = get_settings().kafka
    specs = indexer_topics(args.topic, args.partitions)
    admin = AdminClient(client_config(settings))
    existing = set(admin.list_topics(timeout=15).topics)
    pending = missing(specs, existing)
    for spec in specs:
        state = "falta" if spec in pending else "ya existe"
        print(f"{spec.name}: {spec.partitions} particiones ({state})")
    if not pending:
        print("Nada que crear.")
        return
    if not args.apply:
        print("Dry-run: añade --apply para crearlos.")
        return
    futures = admin.create_topics(
        [
            # replication_factor = -1: el del clúster (MSK Serverless replica 3 veces y no deja
            # elegir).
            NewTopic(
                spec.name,
                num_partitions=spec.partitions,
                replication_factor=-1,
                config={"retention.ms": str(RETENTION_MS)},
            )
            for spec in pending
        ]
    )
    for name, future in futures.items():
        future.result()
        print(f"{name}: creado")


if __name__ == "__main__":
    main()
