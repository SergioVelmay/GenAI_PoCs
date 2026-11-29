"""Simulador del partner (pasada 6.P3, solo local): un tercero con su propio OAuth y su API.

Hace de "programa de puntos de un organizador partner" de Genaipocs: el cliente tiene allí una
cuenta propia (otro usuario, otro IdP) y la vincula para que el asistente consulte sus puntos.
Es lo que en la nube sería la API de cualquier tercero detrás de AgentCore Identity, el credential
manager de APIM o Agent Identity.

- `GET /oauth/authorize`: pantalla de consentimiento (authorization code, PKCE S256 obligatorio).
- `POST /oauth/authorize`: el cliente acepta (o deniega) y vuelve al `redirect_uri` con el código.
- `POST /oauth/token`: código + `code_verifier` → access token opaco (1 h).
- `GET /v1/me/points`: los puntos del socio dueño del token.

Todo en memoria; los socios son sintéticos.

    uv run python -m genaipocs_mcp partner-sim        # http://127.0.0.1:8110
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from html import escape
from urllib.parse import urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

_FIELDS = ("client_id", "redirect_uri", "scope", "state", "code_challenge")


@dataclass(frozen=True, slots=True)
class PartnerMember:
    member_id: str
    name: str
    points: int
    tier: str


DEFAULT_MEMBERS: Mapping[str, PartnerMember] = {
    m.member_id: m
    for m in (
        PartnerMember("mem_0001", "Socia de prueba", 1250, "gold"),
        PartnerMember("mem_0002", "Socio de prueba", 80, "basic"),
    )
}


@dataclass(slots=True)
class _Grant:
    member_id: str
    client_id: str
    redirect_uri: str
    scope: str
    code_challenge: str
    expires_at: float


@dataclass(slots=True)
class PartnerState:
    codes: dict[str, _Grant] = field(default_factory=dict)
    tokens: dict[str, tuple[str, float]] = field(default_factory=dict)


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _redirect(uri: str, **params: str) -> RedirectResponse:
    separator = "&" if "?" in uri else "?"
    return RedirectResponse(f"{uri}{separator}{urlencode(params)}", status_code=302)


def create_partner_app(
    *,
    client_id: str = "genaipocs-gateway",
    client_secret: str = "",
    redirect_uris: Collection[str] = ("http://127.0.0.1:8100/oauth/partner/callback",),
    members: Mapping[str, PartnerMember] = DEFAULT_MEMBERS,
    state: PartnerState | None = None,
) -> Starlette:
    store = state or PartnerState()

    def _valid_client(params: Mapping[str, str]) -> str | None:
        if params.get("client_id") != client_id:
            return "client_id desconocido"
        if params.get("redirect_uri") not in redirect_uris:
            return "redirect_uri no registrado"
        return None

    async def authorize_page(request: Request) -> Response:
        params = dict(request.query_params)
        problem = _valid_client(params)
        if problem:  # Nunca se redirige a un redirect_uri no registrado (open redirect).
            return HTMLResponse(f"<p>{escape(problem)}</p>", status_code=400)
        if params.get("response_type") != "code" or params.get("code_challenge_method") != "S256":
            return _redirect(
                params["redirect_uri"], error="invalid_request", state=params.get("state", "")
            )
        hidden = "".join(
            f'<input type="hidden" name="{name}" value="{escape(params.get(name, ""))}">'
            for name in _FIELDS
        )
        options = "".join(
            f'<option value="{escape(m.member_id)}">{escape(m.name)} ({m.member_id})</option>'
            for m in members.values()
        )
        return HTMLResponse(
            "<h1>Programa de puntos del partner</h1>"
            f"<p>Genaipocs pide permiso para: <b>{escape(params.get('scope', ''))}</b></p>"
            f'<form method="post">{hidden}<select name="member_id">{options}</select>'
            '<button name="action" value="allow">Autorizar</button>'
            '<button name="action" value="deny">Denegar</button></form>'
        )

    async def authorize_submit(request: Request) -> Response:
        form = {k: str(v) for k, v in (await request.form()).items()}
        problem = _valid_client(form)
        if problem:
            return HTMLResponse(f"<p>{escape(problem)}</p>", status_code=400)
        if form.get("action") != "allow":
            return _redirect(form["redirect_uri"], error="access_denied", state=form["state"])
        if form.get("member_id") not in members:
            return _redirect(form["redirect_uri"], error="access_denied", state=form["state"])
        code = secrets.token_urlsafe(24)
        store.codes[code] = _Grant(
            member_id=form["member_id"],
            client_id=form["client_id"],
            redirect_uri=form["redirect_uri"],
            scope=form.get("scope", ""),
            code_challenge=form["code_challenge"],
            expires_at=time.monotonic() + 60,
        )
        return _redirect(form["redirect_uri"], code=code, state=form["state"])

    async def token(request: Request) -> Response:
        form = {k: str(v) for k, v in (await request.form()).items()}
        if form.get("grant_type") != "authorization_code":
            return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
        if form.get("client_id") != client_id or (
            client_secret and form.get("client_secret") != client_secret
        ):
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        grant = store.codes.pop(form.get("code", ""), None)  # Un código, un solo uso.
        if (
            grant is None
            or grant.expires_at < time.monotonic()
            or grant.redirect_uri != form.get("redirect_uri")
            or grant.client_id != form.get("client_id")
            or pkce_challenge(form.get("code_verifier", "")) != grant.code_challenge
        ):
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        access_token = secrets.token_urlsafe(32)
        store.tokens[access_token] = (grant.member_id, time.monotonic() + 3600)
        return JSONResponse(
            {
                "access_token": access_token,
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": grant.scope,
            }
        )

    async def points(request: Request) -> Response:
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        entry = store.tokens.get(value) if scheme.lower() == "bearer" else None
        if entry is None or entry[1] < time.monotonic():
            return JSONResponse(
                {"error": "invalid_token"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
            )
        member = members[entry[0]]
        return JSONResponse(
            {"member_id": member.member_id, "points": member.points, "tier": member.tier}
        )

    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok", "server": "partner-sim"})

    return Starlette(
        routes=[
            Route("/oauth/authorize", authorize_page, methods=["GET"]),
            Route("/oauth/authorize", authorize_submit, methods=["POST"]),
            Route("/oauth/token", token, methods=["POST"]),
            Route("/v1/me/points", points, methods=["GET"]),
            Route("/health", health, methods=["GET"]),
        ]
    )
