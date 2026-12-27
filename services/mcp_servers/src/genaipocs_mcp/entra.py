"""Token exchange con Entra ID On-Behalf-Of (OBO) para el MCP Gateway en Azure (fase 14).

El gateway recibe el token del usuario (audience del gateway) y pide a Entra un token NUEVO
para cada servidor MCP en nombre de ese usuario: audience = App ID URI del servidor y solo su
scope. Nunca se reenvía el token de entrada (sin *token passthrough*).

Requisitos en Entra, como código en `infra/terraform/azure-identity` (S.6, parte 5; se aplica
en la 14 B, en el tenant personal):
- Una App Registration por servidor MCP y otra para el gateway, cada una con su App ID URI
  (`api://genaipocs-mcp/<servidor>`) y sus scopes (`orders:read`...), con tokens v1.
- El gateway, cliente confidencial con permiso delegado sobre los scopes de los servidores. Se
  autentica con un secreto (prueba desde local) o, en Container Apps, con una credencial federada:
  el token de su identidad gestionada hace de aserción de cliente y no hay ningún secreto.
- El `customer_id` de Genaipocs no está en el token de Entra: `MCP__CUSTOMER_CLAIM=oid` y el
  mapeo `MCP__IDENTITY_LINKS` (`genaipocs_mcp.auth.token_identity`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from genaipocs_core.config import McpEntraSettings


class _AccessToken(Protocol):
    @property
    def token(self) -> str: ...


class OboCredential(Protocol):
    """Subconjunto de `azure.identity.aio.OnBehalfOfCredential` que usa el exchanger."""

    async def get_token(self, *scopes: str) -> _AccessToken: ...

    async def close(self) -> None: ...


# Recurso del token de la identidad gestionada que Entra acepta como aserción de cliente (nube
# pública). Es la audiencia de la credencial federada en `azure-identity`.
FEDERATED_TOKEN_SCOPE = "api://AzureADTokenExchange/.default"


class FederatedOboCredential:
    """OBO sin secreto: la aserción de cliente es el token de la identidad gestionada.

    `client_assertion_func` de azure-identity es síncrona: el token se pide antes, sin bloquear el
    bucle de eventos, y la función solo lo devuelve. `client_token` lo guarda en caché hasta que
    está a punto de caducar.
    """

    def __init__(
        self,
        client_token: Callable[[], Awaitable[str]],
        obo_for: Callable[[Callable[[], str]], OboCredential],
    ) -> None:
        self._client_token = client_token
        self._obo_for = obo_for

    async def get_token(self, *scopes: str) -> _AccessToken:
        assertion = await self._client_token()
        credential = self._obo_for(lambda: assertion)
        try:
            return await credential.get_token(*scopes)
        finally:
            await credential.close()

    async def close(self) -> None:
        """La credencial OBO se cierra en cada petición; la de la identidad es compartida."""


def entra_scopes(audience: str, scopes: Sequence[str]) -> list[str]:
    """Entra pide los scopes calificados con el recurso: `<App ID URI>/<scope>`."""
    if not scopes:
        raise ValueError("OBO necesita al menos un scope")
    return [f"{audience.rstrip('/')}/{scope}" for scope in scopes]


class EntraOboExchanger:
    """`TokenExchanger` real: un `OnBehalfOfCredential` por petición (cada uno con su aserción)."""

    def __init__(self, credential_for: Callable[[str], OboCredential]) -> None:
        self._credential_for = credential_for

    @classmethod
    def from_client_secret(
        cls, *, tenant_id: str, client_id: str, client_secret: str
    ) -> EntraOboExchanger:
        from azure.identity.aio import OnBehalfOfCredential

        def credential_for(assertion: str) -> OboCredential:
            return OnBehalfOfCredential(
                tenant_id, client_id, client_secret=client_secret, user_assertion=assertion
            )

        return cls(credential_for)

    @classmethod
    def from_managed_identity(
        cls, *, tenant_id: str, client_id: str, identity_client_id: str
    ) -> EntraOboExchanger:
        from azure.identity.aio import ManagedIdentityCredential, OnBehalfOfCredential

        # Una para toda la vida del proceso: guarda el token de la identidad en caché.
        identity = ManagedIdentityCredential(client_id=identity_client_id)

        async def client_token() -> str:
            token = await identity.get_token(FEDERATED_TOKEN_SCOPE)
            return str(token.token)

        def credential_for(assertion: str) -> OboCredential:
            def obo_for(client_assertion: Callable[[], str]) -> OboCredential:
                return OnBehalfOfCredential(
                    tenant_id,
                    client_id,
                    client_assertion_func=client_assertion,
                    user_assertion=assertion,
                )

            return FederatedOboCredential(client_token, obo_for)

        return cls(credential_for)

    @classmethod
    def from_settings(cls, entra: McpEntraSettings) -> EntraOboExchanger:
        secret = entra.client_secret.get_secret_value()
        if not (
            entra.tenant_id and entra.client_id and (secret or entra.managed_identity_client_id)
        ):
            raise SystemExit(
                "MCP__EXCHANGER=entra necesita MCP__ENTRA__TENANT_ID, MCP__ENTRA__CLIENT_ID y "
                "MCP__ENTRA__CLIENT_SECRET (salidas de infra/terraform/azure-identity) o "
                "MCP__ENTRA__MANAGED_IDENTITY_CLIENT_ID (identidad gestionada, en Container Apps)."
            )
        if entra.managed_identity_client_id:
            return cls.from_managed_identity(
                tenant_id=entra.tenant_id,
                client_id=entra.client_id,
                identity_client_id=entra.managed_identity_client_id,
            )
        return cls.from_client_secret(
            tenant_id=entra.tenant_id, client_id=entra.client_id, client_secret=secret
        )

    async def exchange(
        self, *, subject: str, assertion: str, audience: str, scopes: Sequence[str]
    ) -> str:
        if not assertion:
            raise ValueError("OBO necesita el token de entrada del usuario")
        credential = self._credential_for(assertion)
        try:
            token = await credential.get_token(*entra_scopes(audience, scopes))
        finally:
            await credential.close()
        return token.token
