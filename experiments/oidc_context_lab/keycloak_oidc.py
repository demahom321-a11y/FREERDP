"""Test-only OIDC verifier and Starlette middleware for the Keycloak lab.

This module is deliberately outside the installable package. Production hosts
should use their established OIDC integration and supply only verified context
to MCP Release Check; this lab exists to exercise the boundary end to end.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import anyio
import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError, PyJWTError
from starlette.responses import JSONResponse

from mcp_release_check.context_equivalence import (
    AuthorizationContext,
    ContextEquivalenceOracle,
)
from mcp_release_check.context_fence import ContextBinding
from mcp_release_check.fingerprints import context_fingerprint
from mcp_release_check.sqlite_fence import ActiveDeliveryGateError, SQLiteContextEpochFence

_POLICY_EPOCH = re.compile(r"^(0|[1-9][0-9]{0,18})$")
_TOKEN_ALGORITHM = "RS256"
_PROTOCOL_REVISION = "2026-07-28"


class OIDCConfigurationError(RuntimeError):
    """The configured OIDC issuer metadata is incomplete or unsafe."""


class OIDCTokenRejected(ValueError):
    """An access token is invalid for this resource server."""


class OIDCProviderUnavailable(RuntimeError):
    """The configured identity provider could not serve signing keys."""


@dataclass(frozen=True, slots=True)
class VerifiedOIDCContext:
    issuer: str
    subject: str
    client_id: str
    audiences: tuple[str, ...]
    tenant: str
    policy_epoch: int
    scopes: tuple[str, ...]
    realm_roles: tuple[str, ...]

    def authorization_context(self) -> AuthorizationContext:
        return AuthorizationContext(
            issuer=self.issuer,
            subject=self.subject,
            oauth_client_id=self.client_id,
            audiences=self.audiences,
            tenant=self.tenant,
            effective_scopes=self.scopes,
            roles=self.realm_roles,
            policy_revision=self.policy_epoch,
        )

    def binding(
        self,
        *,
        hmac_key: bytes,
        server_identity: str,
        tool_catalog: Mapping[str, Any],
    ) -> ContextBinding:
        authorization_context = self.authorization_context()
        return ContextBinding(
            authorization_context_fingerprint=ContextEquivalenceOracle().fingerprint(
                authorization_context,
                secret=hmac_key,
            ),
            server_identity_fingerprint=context_fingerprint(
                hmac_key, "server_identity", server_identity
            ),
            protocol_revision=_PROTOCOL_REVISION,
            tool_catalog_fingerprint=context_fingerprint(hmac_key, "tool_catalog", tool_catalog),
        )


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise OIDCConfigurationError("OIDC endpoint URL is not an allowed absolute HTTP(S) URL")
    return (parts.scheme.lower(), parts.hostname.lower(), parts.port)


def _fetch_json(url: str, *, timeout: float = 5.0) -> dict[str, Any]:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "mcp-release-check-oidc-lab/0.1",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != HTTPStatus.OK:
                raise OIDCConfigurationError("OIDC discovery returned a non-200 response")
            payload = json.loads(response.read(1024 * 1024))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise OIDCConfigurationError("Unable to retrieve OIDC discovery metadata") from exc
    if not isinstance(payload, dict):
        raise OIDCConfigurationError("OIDC discovery metadata must be a JSON object")
    return payload


class KeycloakAccessTokenVerifier:
    """Verify access tokens using discovery metadata and the issuer's JWKS."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        authorized_client_id: str,
        hmac_key: bytes,
        server_identity: str,
        tool_catalog: Mapping[str, Any],
    ) -> None:
        self.issuer = issuer.rstrip("/")
        self.audience = audience
        self.authorized_client_id = authorized_client_id
        if not isinstance(hmac_key, bytes) or len(hmac_key) < 32:
            raise ValueError("hmac_key must contain at least 32 bytes")
        self.hmac_key = hmac_key
        self.server_identity = server_identity
        self.tool_catalog = dict(tool_catalog)

        discovery = _fetch_json(f"{self.issuer}/.well-known/openid-configuration")
        if discovery.get("issuer") != self.issuer:
            raise OIDCConfigurationError("OIDC discovery issuer does not match configured issuer")

        jwks_uri = discovery.get("jwks_uri")
        if not isinstance(jwks_uri, str):
            raise OIDCConfigurationError("OIDC discovery is missing jwks_uri")
        if _origin(jwks_uri) != _origin(self.issuer):
            raise OIDCConfigurationError("JWKS endpoint must share the configured issuer origin")

        self.jwks_uri = jwks_uri
        self._jwks = PyJWKClient(
            jwks_uri,
            cache_jwk_set=True,
            lifespan=60,
            timeout=5,
        )

    def verify_access_token(self, token: str) -> VerifiedOIDCContext:
        if not isinstance(token, str) or not token or len(token) > 16_384:
            raise OIDCTokenRejected("Access token is missing or exceeds the accepted size")

        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != _TOKEN_ALGORITHM:
                raise OIDCTokenRejected("Access token algorithm is not allowed")
            if not isinstance(header.get("kid"), str) or not header["kid"]:
                raise OIDCTokenRejected("Access token has no signing key identifier")

            signing_key = self._jwks.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=[_TOKEN_ALGORITHM],
                issuer=self.issuer,
                audience=self.audience,
                leeway=2,
                options={
                    "require": ["exp", "iat", "iss", "sub", "aud", "azp"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_iat": True,
                    "verify_iss": True,
                    "verify_aud": True,
                },
            )
        except OIDCTokenRejected:
            raise
        except PyJWKClientConnectionError as exc:
            raise OIDCProviderUnavailable("OIDC signing keys could not be retrieved") from exc
        except (PyJWTError, PyJWKClientError, TypeError, ValueError) as exc:
            raise OIDCTokenRejected("Access token validation failed") from exc

        if claims.get("azp") != self.authorized_client_id:
            raise OIDCTokenRejected("Access token was issued to another OAuth client")

        subject = claims.get("sub")
        tenant = claims.get("tenant")
        if not isinstance(subject, str) or not subject:
            raise OIDCTokenRejected("Access token has no valid subject")
        if not isinstance(tenant, str) or not tenant.strip():
            raise OIDCTokenRejected("Access token has no valid tenant binding")

        raw_epoch = claims.get("policy_epoch")
        if isinstance(raw_epoch, bool) or not (
            isinstance(raw_epoch, int)
            or (isinstance(raw_epoch, str) and _POLICY_EPOCH.fullmatch(raw_epoch))
        ):
            raise OIDCTokenRejected("Access token has no valid policy epoch")
        policy_epoch = int(raw_epoch)
        if policy_epoch < 0:
            raise OIDCTokenRejected("Access token has a negative policy epoch")

        raw_audience = claims.get("aud")
        audiences = [raw_audience] if isinstance(raw_audience, str) else raw_audience
        if not isinstance(audiences, list) or not all(
            isinstance(item, str) and item for item in audiences
        ):
            raise OIDCTokenRejected("Access token audience has an invalid shape")

        raw_scope = claims.get("scope", "")
        if not isinstance(raw_scope, str):
            raise OIDCTokenRejected("Access token scope claim has an invalid shape")
        scopes = sorted(set(raw_scope.split()))

        realm_access = claims.get("realm_access", {})
        if not isinstance(realm_access, dict):
            raise OIDCTokenRejected("Access token realm roles have an invalid shape")
        raw_roles = realm_access.get("roles", [])
        if not isinstance(raw_roles, list) or not all(
            isinstance(role, str) and role for role in raw_roles
        ):
            raise OIDCTokenRejected("Access token realm roles have an invalid shape")
        roles = sorted(set(raw_roles))

        return VerifiedOIDCContext(
            issuer=self.issuer,
            subject=subject,
            client_id=self.authorized_client_id,
            audiences=tuple(sorted(set(audiences))),
            tenant=tenant,
            policy_epoch=policy_epoch,
            scopes=tuple(scopes),
            realm_roles=tuple(roles),
        )

    def context_binding(self, context: VerifiedOIDCContext) -> ContextBinding:
        return context.binding(
            hmac_key=self.hmac_key,
            server_identity=self.server_identity,
            tool_catalog=self.tool_catalog,
        )


class OIDCContextMiddleware:
    """Test host middleware: verify JWT, enforce live epoch, then transition fence."""

    def __init__(
        self,
        app: Any,
        *,
        verifier: KeycloakAccessTokenVerifier,
        fence: SQLiteContextEpochFence,
        current_policy_epoch: Callable[[str, str, str], int | None],
    ) -> None:
        self.app = app
        self.verifier = verifier
        self.fence = fence
        self.current_policy_epoch = current_policy_epoch

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", ()))
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, separator, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not token or " " in token:
            await JSONResponse(
                {"error": "invalid_token"},
                status_code=HTTPStatus.UNAUTHORIZED,
            )(scope, receive, send)
            return

        try:
            context = await anyio.to_thread.run_sync(
                self.verifier.verify_access_token,
                token,
            )
        except OIDCTokenRejected:
            await JSONResponse(
                {"error": "invalid_token"},
                status_code=HTTPStatus.UNAUTHORIZED,
            )(scope, receive, send)
            return
        except (OIDCConfigurationError, OIDCProviderUnavailable, URLError, TimeoutError):
            await JSONResponse(
                {"error": "identity_provider_unavailable"},
                status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            )(scope, receive, send)
            return

        current_epoch = self.current_policy_epoch(
            context.issuer,
            context.subject,
            context.tenant,
        )
        if current_epoch is None or current_epoch != context.policy_epoch:
            await JSONResponse(
                {"error": "stale_authorization_context"},
                status_code=HTTPStatus.UNAUTHORIZED,
            )(scope, receive, send)
            return

        try:
            transition = self.fence.transition(self.verifier.context_binding(context))
        except ActiveDeliveryGateError:
            await JSONResponse(
                {"error": "context_transition_pending"},
                status_code=HTTPStatus.CONFLICT,
            )(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        state["mcp_verified_context"] = context
        state["mcp_epoch"] = transition.current_epoch
        await self.app(scope, receive, send)
