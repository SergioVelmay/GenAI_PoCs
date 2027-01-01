from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from azure.core.exceptions import ClientAuthenticationError
from pydantic import SecretStr

from genaipocs_core.config import McpEntraSettings
from genaipocs_mcp.entra import (
    EntraOboExchanger,
    FederatedOboCredential,
    entra_scopes,
)


@dataclass
class _Token:
    token: str


@dataclass
class FakeOboCredential:
    assertion: str
    requested: list[tuple[str, ...]] = field(default_factory=list)
    closed: bool = False

    async def get_token(self, *scopes: str) -> _Token:
        self.requested.append(scopes)
        return _Token(f"obo:{self.assertion}:{' '.join(scopes)}")

    async def close(self) -> None:
        self.closed = True


def test_scopes_are_qualified_with_the_server_app_id_uri() -> None:
    assert entra_scopes("api://genaipocs-mcp/ticketing/", ["orders:read"]) == [
        "api://genaipocs-mcp/ticketing/orders:read"
    ]
    with pytest.raises(ValueError):
        entra_scopes("api://genaipocs-mcp/ticketing", [])


async def test_obo_uses_the_incoming_token_and_closes_the_credential() -> None:
    created: list[FakeOboCredential] = []

    def credential_for(assertion: str) -> FakeOboCredential:
        created.append(FakeOboCredential(assertion))
        return created[-1]

    exchanger = EntraOboExchanger(credential_for)
    token = await exchanger.exchange(
        subject="cus_1",
        assertion="user-token",
        audience="api://genaipocs-mcp/refunds",
        scopes=["refunds:write"],
    )

    assert token == "obo:user-token:api://genaipocs-mcp/refunds/refunds:write"
    [credential] = created
    assert credential.requested == [("api://genaipocs-mcp/refunds/refunds:write",)]
    assert credential.closed
    with pytest.raises(ValueError, match="token de entrada"):
        await exchanger.exchange(subject="cus_1", assertion="", audience="a", scopes=["s"])


def test_real_credential_is_built_lazily_without_network() -> None:
    exchanger = EntraOboExchanger.from_client_secret(
        tenant_id="00000000-0000-0000-0000-000000000000", client_id="c", client_secret="s"
    )
    assert isinstance(exchanger, EntraOboExchanger)


def test_entra_exchanger_needs_its_three_settings() -> None:
    """S.6: sin tenant, cliente o credencial, el gateway no arranca (no falla en el primer OBO)."""
    with pytest.raises(SystemExit, match="MCP__ENTRA__CLIENT_SECRET") as error:
        EntraOboExchanger.from_settings(McpEntraSettings(tenant_id="t", client_id="c"))
    assert "MCP__ENTRA__MANAGED_IDENTITY_CLIENT_ID" in str(error.value)
    complete = McpEntraSettings(tenant_id="t", client_id="c", client_secret=SecretStr("s"))
    assert isinstance(EntraOboExchanger.from_settings(complete), EntraOboExchanger)


async def test_federated_obo_presents_the_managed_identity_token_as_client_assertion() -> None:
    """14 B.8b: sin secreto. Cada OBO lleva la aserción de cliente vigente y la del usuario."""
    client_tokens = iter(["identidad-1", "identidad-2"])
    created: list[tuple[str, FakeOboCredential]] = []

    async def client_token() -> str:
        return next(client_tokens)

    def credential_for(assertion: str) -> FederatedOboCredential:
        def obo_for(client_assertion: Callable[[], str]) -> FakeOboCredential:
            created.append((client_assertion(), FakeOboCredential(assertion)))
            return created[-1][1]

        return FederatedOboCredential(client_token, obo_for)

    exchanger = EntraOboExchanger(credential_for)
    for user in ("ana", "luis"):
        token = await exchanger.exchange(
            subject=user, assertion=user, audience="api://mcp/ticketing", scopes=["orders:read"]
        )
        assert token == f"obo:{user}:api://mcp/ticketing/orders:read"

    assert [(client, obo.assertion) for client, obo in created] == [
        ("identidad-1", "ana"),
        ("identidad-2", "luis"),
    ]
    assert all(obo.closed for _, obo in created)


class FakeSdk:
    """Sustituye a `azure.identity.aio`: guarda cómo se crean las credenciales y qué piden."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, identity_fails: bool = False) -> None:
        self.identities: list[str] = []
        self.identity_scopes: list[tuple[str, ...]] = []
        self.obo: list[dict[str, Any]] = []
        sdk = self

        class ManagedIdentityCredential:
            def __init__(self, *, client_id: str) -> None:
                sdk.identities.append(client_id)

            async def get_token(self, *scopes: str) -> _Token:
                sdk.identity_scopes.append(scopes)
                if identity_fails:
                    raise ClientAuthenticationError("identidad gestionada no disponible")
                return _Token(CLIENT_ASSERTION)

        class OnBehalfOfCredential(FakeOboCredential):
            def __init__(self, tenant_id: str, client_id: str, **kwargs: Any) -> None:
                super().__init__(kwargs["user_assertion"])
                sdk.obo.append({"tenant": tenant_id, "client": client_id, **kwargs})

        monkeypatch.setattr(
            "azure.identity.aio.ManagedIdentityCredential", ManagedIdentityCredential
        )
        monkeypatch.setattr("azure.identity.aio.OnBehalfOfCredential", OnBehalfOfCredential)


CLIENT_ASSERTION = "ASERCION-FALSA"
USER_TOKEN = "TOKEN-DE-USUARIO-FALSO"


async def exchange_as_user(exchanger: EntraOboExchanger) -> str:
    return await exchanger.exchange(
        subject="oid-1",
        assertion=USER_TOKEN,
        audience="api://mcp/ticketing",
        scopes=["orders:read"],
    )


async def test_managed_identity_is_created_once_and_asks_for_the_exchange_audience(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = FakeSdk(monkeypatch)
    exchanger = EntraOboExchanger.from_settings(
        McpEntraSettings(tenant_id="t", client_id="gw", managed_identity_client_id="uami")
    )
    await exchange_as_user(exchanger)
    await exchange_as_user(exchanger)

    assert sdk.identities == ["uami"]  # Una por proceso: es la que guarda el token en caché.
    assert set(sdk.identity_scopes) == {("api://AzureADTokenExchange/.default",)}
    assert len(sdk.obo) == 2  # El OBO, uno por petición.
    for call in sdk.obo:
        assert (call["tenant"], call["client"]) == ("t", "gw")
        assert call["client_assertion_func"]() == CLIENT_ASSERTION
        assert "client_secret" not in call


async def test_without_the_identity_the_secret_path_does_not_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = FakeSdk(monkeypatch)
    exchanger = EntraOboExchanger.from_settings(
        McpEntraSettings(tenant_id="t", client_id="gw", client_secret=SecretStr("s"))
    )
    await exchange_as_user(exchanger)
    assert sdk.identities == []
    assert sdk.obo == [
        {"tenant": "t", "client": "gw", "client_secret": "s", "user_assertion": USER_TOKEN}
    ]


async def test_a_failing_identity_stops_before_entra_and_leaks_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sdk = FakeSdk(monkeypatch, identity_fails=True)
    exchanger = EntraOboExchanger.from_settings(
        McpEntraSettings(tenant_id="t", client_id="gw", managed_identity_client_id="uami")
    )
    with caplog.at_level("DEBUG"), pytest.raises(ClientAuthenticationError) as error:
        await exchange_as_user(exchanger)
    assert sdk.obo == []  # No llega a pedir nada a Entra ni, por tanto, al servidor.
    for output in (str(error.value), repr(error.value), caplog.text):
        assert USER_TOKEN not in output
        assert CLIENT_ASSERTION not in output


def test_the_real_federated_credential_is_built_without_network_or_secret() -> None:
    settings = McpEntraSettings(
        tenant_id="00000000-0000-0000-0000-000000000000",
        client_id="c",
        managed_identity_client_id="uami",
    )
    assert isinstance(EntraOboExchanger.from_settings(settings), EntraOboExchanger)
