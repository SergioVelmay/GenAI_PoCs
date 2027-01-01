"""Token de servicio de Entra ID con una identidad gestionada, sin secretos (14 B)."""

from __future__ import annotations

from collections.abc import Callable


def managed_identity_token_fetcher(client_id: str) -> Callable[[str], str]:
    """`audience` → token de aplicación para ese App ID URI, con los *app roles* asignados."""
    if not client_id:
        raise ValueError(
            "A2A__IDENTITY=azure necesita A2A__MANAGED_IDENTITY_CLIENT_ID en el orquestador."
        )
    from azure.identity import ManagedIdentityCredential

    credential = ManagedIdentityCredential(client_id=client_id)

    def fetch(audience: str) -> str:
        # Una aplicación no pide permisos sueltos: `.default` trae los roles que tiene asignados.
        return str(credential.get_token(f"{audience.rstrip('/')}/.default").token)

    return fetch
