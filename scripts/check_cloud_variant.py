"""Arranque de un servicio con solo el SDK de su nube, sin red, sin credenciales y sin coste.

En desarrollo están instalados los SDK de las tres nubes, así que un `import` de otra nube no falla
hasta desplegar la imagen (13.7: Titan importaba `openai` y el edge no arrancaba en la variante
`aws-`). Este script construye las piezas que cada servicio crea al arrancar y se ejecuta con las
mismas dependencias que instala el Dockerfile:

    uv run --isolated --no-dev --no-editable --package retrieval --extra aws \
        python scripts/check_cloud_variant.py retrieval aws
"""

from __future__ import annotations

import argparse
import asyncio
import os
from typing import Any

AZURE = {
    "llm_provider": "azure",
    "azure_openai": {"endpoint": "https://prueba.openai.azure.com"},
    "azure_search": {"endpoint": "https://prueba.search.windows.net"},
    "cosmos": {"endpoint": "https://prueba.documents.azure.com:443/"},
    "content_safety": {"endpoint": "https://prueba.cognitiveservices.azure.com"},
    "azure_language": {"endpoint": "https://prueba.cognitiveservices.azure.com"},
    "guardrails": {"shield": "azure", "pii": "azure"},
}
AWS = {
    "llm_provider": "aws",
    "bedrock": {"rerank_model_arn": "arn:aws:bedrock:eu-north-1::foundation-model/prueba"},
    "bedrock_kb": {"knowledge_base_id": "PRUEBA1234"},
    "bedrock_guardrail": {"guardrail_id": "prueba"},
    "guardrails": {"shield": "bedrock", "pii": "aws"},
}
GCP = {
    "llm_provider": "gcp",
    "gcp": {"project": "prueba"},
    "gemini": {"enterprise": True},
    "gcp_model_armor": {"template": "prueba"},
    "guardrails": {"shield": "gcp", "pii": "gcp"},
}
SETTINGS: dict[str, dict[str, Any]] = {"azure": AZURE, "aws": AWS, "gcp": GCP}

# Composiciones de retrieval que cada nube despliega.
RETRIEVAL: dict[str, list[dict[str, Any]]] = {
    "azure": [
        {"backend": "azure_search", "embeddings": "azure", "llm": "gateway"},
        {"backend": "pgvector", "embeddings": "azure"},
        {"backend": "cosmos", "embeddings": "azure"},
    ],
    "aws": [
        {"backend": "s3_vectors", "embeddings": "bedrock", "llm": "gateway"},
        {"backend": "pgvector", "embeddings": "bedrock", "reranker": "bedrock"},
        {"managed": "bedrock_kb"},
    ],
    "gcp": [
        {"backend": "gcp_firestore", "embeddings": "gcp", "llm": "gateway"},
        {"backend": "gcp_vector_search", "embeddings": "gcp", "reranker": "gcp"},
        {"backend": "pgvector", "embeddings": "gcp"},
    ],
}


def fake_credentials(cloud: str) -> None:
    """Credenciales ficticias: construir un cliente no llama a la nube, pero algunos las piden."""
    if cloud == "aws":
        os.environ |= {"AWS_ACCESS_KEY_ID": "prueba", "AWS_SECRET_ACCESS_KEY": "prueba"}
        for name in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
            os.environ.pop(name, None)
    if cloud == "gcp":
        import google.auth
        from google.auth.credentials import AnonymousCredentials

        anonymous = AnonymousCredentials()  # type: ignore[no-untyped-call]
        google.auth.default = lambda *_args, **_kwargs: (anonymous, "prueba")


async def check_retrieval(cloud: str) -> None:
    from genaipocs_core.config import Settings
    from retrieval.cloud import build_cloud_parts
    from retrieval.settings import RetrievalSettings

    settings = Settings(_env_file=None, **SETTINGS[cloud])
    for values in RETRIEVAL[cloud]:
        parts = await build_cloud_parts(RetrievalSettings(_env_file=None, **values), settings)
        await parts.aclose()
        print(f"  retrieval: {parts.components}")


async def check_edge(cloud: str) -> None:
    import edge_api.app  # noqa: F401

    await check_retrieval(cloud)


async def check_agents(cloud: str) -> None:
    import orchestrator.serve
    import orchestrator.worker  # noqa: F401
    from booking_agent.guardrails import build_pii_detector, build_shield
    from genaipocs_core.adapters.llm_factory import build_gateway
    from genaipocs_core.config import Settings
    from orchestrator.checkpoints import dynamodb_checkpointer

    settings = Settings(_env_file=None, **SETTINGS[cloud])
    build_gateway(settings)
    build_pii_detector(settings)
    async with build_shield(settings) as shield:
        print(f"  agentes: gateway, PII y {type(shield).__name__}")
    if cloud == "aws":
        from genaipocs_core.config import A2ASettings
        from genaipocs_core.domain import Specialist
        from orchestrator.bootstrap import a2a_token_source

        a2a = settings.model_copy(update={"a2a": A2ASettings(identity="aws")})
        a2a_token_source(a2a, Specialist.KNOWLEDGE)
        async with dynamodb_checkpointer(settings.dynamodb) as saver:
            print(f"  agentes: A2A con STS y {type(saver).__name__}")
    if cloud == "azure":
        from genaipocs_core.adapters.entra_tokens import managed_identity_token_fetcher

        managed_identity_token_fetcher("00000000-0000-0000-0000-000000000000")
        print("  agentes: A2A con la identidad gestionada de Entra ID")
    await check_retrieval(cloud)


async def check_mcp(cloud: str) -> None:
    import genaipocs_mcp.__main__
    import genaipocs_mcp.gateway

    if cloud == "aws":
        from genaipocs_core.config import McpSettings, StsSettings
        from genaipocs_mcp.aws import StsTokenExchanger

        StsTokenExchanger.from_settings(McpSettings(exchanger="aws"), StsSettings())
    if cloud == "azure":
        import genaipocs_mcp.entra
    if cloud == "gcp":
        import genaipocs_mcp.gcp  # noqa: F401


async def check_ticketing(cloud: str) -> None:
    import ticketing_api.app  # noqa: F401


CHECKS = {
    "edge-api": check_edge,
    "retrieval": check_retrieval,
    "mcp-servers": check_mcp,
    "orchestrator": check_agents,
    "ticketing-api": check_ticketing,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Arranque de un servicio con el SDK de una nube")
    parser.add_argument("service", choices=CHECKS)
    parser.add_argument("cloud", choices=SETTINGS)
    args = parser.parse_args()
    fake_credentials(args.cloud)
    asyncio.run(CHECKS[args.service](args.cloud))
    print(f"{args.service}[{args.cloud}]: arranca")


if __name__ == "__main__":
    main()
