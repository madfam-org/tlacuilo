"""Janua RS256 verification (JWKS), the only identity tlacuilo knows.

Callers are service clients (dhanam, karafiel) holding the role `tlacuilo:extract`
granted through Janua app roles. One verified organization scopes every extraction. No sessions, no
users, no API keys of our own — the same posture as karafiel/core/authentication.py."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import jwt
from fastapi import HTTPException, Request

from .settings import get_settings

log = logging.getLogger(__name__)
_jwks_client: jwt.PyJWKClient | None = None
_ORGANIZATION_CLAIMS = ("org_id", "organization_id", "tenant_org", "org")


def signing_key_for(token: str):
    """Resolve the RS256 public key for a token via Janua's JWKS (cached one hour).
    Tests monkeypatch this function; nothing else in the module knows about keys."""
    global _jwks_client
    if _jwks_client is None:
        base = get_settings().janua_base_url.rstrip("/")
        _jwks_client = jwt.PyJWKClient(f"{base}/.well-known/jwks.json", cache_keys=True, lifespan=3600)
    return _jwks_client.get_signing_key_from_jwt(token).key


@dataclass(frozen=True)
class Principal:
    sub: str
    org_id: str
    roles: frozenset[str] = field(default_factory=frozenset)


def _roles(claims: dict) -> frozenset[str]:
    roles: set[str] = set()
    for key in ("roles", "app_roles", "permissions"):
        value = claims.get(key)
        if isinstance(value, list):
            roles.update(str(v) for v in value)
    for key in ("scope", "scp"):
        value = claims.get(key)
        if isinstance(value, str):
            roles.update(value.split())
    return frozenset(roles)


def _organization_id(claims: dict) -> str:
    scopes = [claims[key] for key in _ORGANIZATION_CLAIMS if claims.get(key) is not None]
    org = scopes[0] if scopes else None
    # Janua mirrors an organization-bound service token's org_id into tenant_id.
    # That mirror must agree when present. It isn't a grant on its own.
    tenant = claims.get("tenant_id")
    if (
        not isinstance(org, str)
        or not 1 <= len(org) <= 128
        or not org.isprintable()
        or any(char.isspace() for char in org)
        or any(scope != org for scope in scopes[1:])
        or (tenant is not None and tenant != org)
    ):
        raise HTTPException(status_code=403, detail={"error": "organization_scope_required"})
    return org


def verify_token(token: str) -> Principal:
    s = get_settings()
    key = signing_key_for(token)
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        audience=s.janua_audience,
        issuer=s.janua_base_url,
        options={"require": ["exp", "iat", "sub"]},
    )
    return Principal(sub=str(claims["sub"]), org_id=_organization_id(claims), roles=_roles(claims))


async def require_principal(request: Request) -> Principal:
    s = get_settings()
    if s.auth_disabled:
        return Principal(
            sub="local", org_id=request.headers.get("x-debug-org") or "local", roles=frozenset({s.required_role})
        )
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail={"error": "missing_bearer"})
    token = header[7:].strip()
    try:
        principal = verify_token(token)
    except jwt.PyJWTError as exc:
        log.info("token rejected: %s", type(exc).__name__)
        raise HTTPException(status_code=401, detail={"error": "invalid_token", "reason": type(exc).__name__}) from None
    if s.required_role not in principal.roles and "tlacuilo:admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"error": "missing_role", "required": s.required_role})
    return principal
