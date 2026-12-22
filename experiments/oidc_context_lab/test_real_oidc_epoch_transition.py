from __future__ import annotations

import json
import os
from dataclasses import replace
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import httpx2
import jwt
import pytest
from starlette.applications import Starlette
from starlette.requests import Request as StarletteRequest
from starlette.responses import JSONResponse
from starlette.routing import Route

from experiments.oidc_context_lab.keycloak_oidc import (
    KeycloakAccessTokenVerifier,
    OIDCContextMiddleware,
    OIDCTokenRejected,
    VerifiedOIDCContext,
)
from mcp_release_check.context_equivalence import (
    ContextEquivalenceOracle,
    ContextEquivalenceStatus,
)
from mcp_release_check.delivery import ContextBoundDeliveryDispatcher
from mcp_release_check.recipient_mailbox import InvocationEpochMailbox, RecipientResultRejected
from mcp_release_check.sqlite_fence import SQLiteContextEpochFence

ISSUER = os.environ.get(
    "MCP_OIDC_ISSUER",
    "http://127.0.0.1:8080/realms/mcp-assurance",
)
CLIENT_ID = "mcp-test-client"
CLIENT_SECRET = "mcp-test-client-secret-only-for-ephemeral-ci"
HMAC_KEY = bytes.fromhex("11" * 32)
TOOL_CATALOG = {"tools": [{"name": "read_report", "inputSchema": {"type": "object"}}]}


def _post_form(url: str, values: dict[str, str]) -> dict[str, Any]:
    request = Request(
        url,
        data=urlencode(values).encode("ascii"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read(1024 * 1024))
    except Exception as exc:
        # Keep the diagnostic useful without echoing request form data,
        # client secrets, passwords, or access tokens.
        from urllib.error import HTTPError

        if isinstance(exc, HTTPError):
            try:
                error_payload = json.loads(exc.read(16 * 1024))
            except (json.JSONDecodeError, OSError):
                error_payload = {}
            safe_error = error_payload if isinstance(error_payload, dict) else {}
            description = safe_error.get("error_description")
            error_code = safe_error.get("error")
            raise AssertionError(
                f"OIDC token endpoint returned HTTP {exc.code}: "
                f"{error_code or 'unknown_error'}; "
                f"{description or 'no error description'}"
            ) from exc
        raise
    if not isinstance(payload, dict):
        raise AssertionError("Identity provider returned a non-object token response")
    return payload


def issue_access_token(
    username: str,
    password: str,
    *,
    client_id: str = CLIENT_ID,
    client_secret: str = CLIENT_SECRET,
) -> str:
    payload = _post_form(
        f"{ISSUER}/protocol/openid-connect/token",
        {
            "grant_type": "password",
            "client_id": client_id,
            "client_secret": client_secret,
            "username": username,
            "password": password,
            "scope": "openid profile email",
        },
    )
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise AssertionError("Identity provider did not return an access token")
    return token


def build_verifier(*, client_id: str = CLIENT_ID) -> KeycloakAccessTokenVerifier:
    return KeycloakAccessTokenVerifier(
        issuer=ISSUER,
        audience="mcp-api",
        authorized_client_id=client_id,
        hmac_key=HMAC_KEY,
        server_identity="mcp-test-server:oidc-lifecycle",
        tool_catalog=TOOL_CATALOG,
    )


class PolicyEpochRegistry:
    """Host-owned authoritative policy revision, separate from a signed JWT."""

    def __init__(self) -> None:
        self._epochs: dict[tuple[str, str, str], int] = {}

    def set(self, context: VerifiedOIDCContext, epoch: int) -> None:
        self._epochs[(context.issuer, context.subject, context.tenant)] = epoch

    def current(self, issuer: str, subject: str, tenant: str) -> int | None:
        return self._epochs.get((issuer, subject, tenant))


def build_app(
    verifier: KeycloakAccessTokenVerifier,
    fence: SQLiteContextEpochFence,
    policies: PolicyEpochRegistry,
) -> Starlette:
    async def current_context(request: StarletteRequest) -> JSONResponse:
        context: VerifiedOIDCContext = request.state.mcp_verified_context
        return JSONResponse(
            {
                "sub": context.subject,
                "tenant": context.tenant,
                "policy_epoch": context.policy_epoch,
                "scopes": list(context.scopes),
                "roles": list(context.realm_roles),
                "aud": list(context.audiences),
                "fence_epoch": request.state.mcp_epoch,
            }
        )

    app = Starlette(routes=[Route("/context", current_context)])
    app.add_middleware(
        OIDCContextMiddleware,
        verifier=verifier,
        fence=fence,
        current_policy_epoch=policies.current,
    )
    return app


async def request_context(client: httpx2.AsyncClient, token: str) -> httpx2.Response:
    return await client.get("/context", headers={"Authorization": f"Bearer {token}"})


def seed_policy_registry(
    policies: PolicyEpochRegistry,
    *contexts: VerifiedOIDCContext,
) -> None:
    for context in contexts:
        policies.set(context, context.policy_epoch)


@pytest.fixture(scope="session")
def oidc_tokens() -> dict[str, str]:
    return {
        "alice": issue_access_token("alice", "Alice-test-password-2026!"),
        "bob": issue_access_token("bob", "Bob-test-password-2026!"),
        "wrong_audience": issue_access_token(
            "alice",
            "Alice-test-password-2026!",
            client_id="wrong-audience-client",
            client_secret="wrong-audience-secret-only-for-ephemeral-ci",
        ),
    }


@pytest.fixture(scope="session")
def verifier() -> KeycloakAccessTokenVerifier:
    return build_verifier()


@pytest.fixture(scope="session")
def verified_contexts(
    verifier: KeycloakAccessTokenVerifier,
    oidc_tokens: dict[str, str],
) -> dict[str, VerifiedOIDCContext]:
    return {
        name: verifier.verify_access_token(token)
        for name, token in oidc_tokens.items()
        if name != "wrong_audience"
    }


def test_real_keycloak_tokens_are_verified_against_discovery_jwks_and_claim_policy(
    verifier: KeycloakAccessTokenVerifier,
    oidc_tokens: dict[str, str],
    verified_contexts: dict[str, VerifiedOIDCContext],
) -> None:
    alice = verified_contexts["alice"]
    bob = verified_contexts["bob"]

    assert verifier.jwks_uri.endswith("/protocol/openid-connect/certs")
    assert alice.issuer == ISSUER
    assert alice.client_id == CLIENT_ID
    assert "mcp-api" in alice.audiences
    assert alice.tenant == "tenant-a"
    assert alice.policy_epoch == 7
    assert {"mcp-reader", "mcp-writer"}.issubset(set(alice.realm_roles))
    assert alice.scopes

    assert bob.subject != alice.subject
    assert bob.tenant == "tenant-b"
    assert bob.policy_epoch == 9
    assert {"mcp-reader", "mcp-admin"}.issubset(set(bob.realm_roles))

    oracle = ContextEquivalenceOracle()
    assert (
        oracle.compare(alice.authorization_context(), replace(alice).authorization_context()).status
        is ContextEquivalenceStatus.EQUIVALENT
    )
    reduced_permissions = replace(
        alice,
        scopes=("reports:read",),
        policy_epoch=alice.policy_epoch + 1,
    )
    reduced_verdict = oracle.compare(
        alice.authorization_context(),
        reduced_permissions.authorization_context(),
    )
    assert reduced_verdict.status is ContextEquivalenceStatus.DIFFERENT
    assert reduced_verdict.changed_dimensions == ("effective_scopes", "policy_revision")

    other_client_verifier = build_verifier(client_id="wrong-audience-client")
    with pytest.raises(OIDCTokenRejected):
        other_client_verifier.verify_access_token(oidc_tokens["wrong_audience"])


def test_verifier_rejects_tampered_signature_and_unsigned_algorithm(
    verifier: KeycloakAccessTokenVerifier,
    oidc_tokens: dict[str, str],
) -> None:
    token = oidc_tokens["alice"]
    header, payload, signature = token.split(".")
    replacement = "A" if signature[0] != "A" else "B"
    tampered = ".".join((header, payload, replacement + signature[1:]))
    with pytest.raises(OIDCTokenRejected):
        verifier.verify_access_token(tampered)

    unsigned = jwt.encode(
        {
            "iss": ISSUER,
            "sub": "forged-subject",
            "aud": "mcp-api",
            "azp": CLIENT_ID,
            "exp": 4_102_444_800,
            "iat": 1_798_000_000,
            "tenant": "tenant-a",
            "policy_epoch": "7",
        },
        key=None,
        algorithm="none",
    )
    with pytest.raises(OIDCTokenRejected):
        verifier.verify_access_token(unsigned)


@pytest.mark.anyio
async def test_real_oidc_identity_drives_a_to_b_to_a_epoch_fencing(
    tmp_path,
    verifier: KeycloakAccessTokenVerifier,
    oidc_tokens: dict[str, str],
    verified_contexts: dict[str, VerifiedOIDCContext],
) -> None:
    context_a = verified_contexts["alice"]
    context_b = verified_contexts["bob"]
    policies = PolicyEpochRegistry()
    seed_policy_registry(policies, context_a, context_b)

    fence = SQLiteContextEpochFence(
        tmp_path / "keycloak-oidc-a-b-a.sqlite3",
        verifier.context_binding(context_a),
        fence_key="conversation:keycloak-oidc-a-b-a",
    )
    app = build_app(verifier, fence, policies)
    invocation_id = "oidc-invocation-alice-before-switch"

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        first_a = await request_context(client, oidc_tokens["alice"])
        assert first_a.status_code == 200
        assert first_a.json()["fence_epoch"] == 1

        lease = fence.begin_operation("oidc-worker-result")
        verdict, delivery_id = fence.enqueue_delivery(
            lease,
            invocation_id=invocation_id,
            payload_ref="secure-result://keycloak-oidc-a-b-a",
        )
        assert verdict.allowed and delivery_id is not None
        assert fence.finish_operation(lease)

        mailbox = InvocationEpochMailbox(
            fence,
            invocation_id=invocation_id,
            epoch=1,
        )

        async def resolve(payload_ref: str) -> dict[str, str]:
            return {"result_ref": payload_ref}

        async def send(result_invocation: str, result_epoch: int, payload: Any) -> None:
            mailbox.publish(result_invocation, result_epoch, payload)

        dispatcher = ContextBoundDeliveryDispatcher(
            fence,
            resolve_payload=resolve,
            send=send,
        )
        dispatch = await dispatcher.deliver_next("keycloak-oidc-worker")
        assert dispatch.status == "sent"
        mailbox.settle(dispatch.status)

        response_b = await request_context(client, oidc_tokens["bob"])
        assert response_b.status_code == 200
        assert response_b.json()["tenant"] == "tenant-b"
        assert response_b.json()["fence_epoch"] == 2

        response_a_again = await request_context(client, oidc_tokens["alice"])
        assert response_a_again.status_code == 200
        assert response_a_again.json()["sub"] == context_a.subject
        assert response_a_again.json()["tenant"] == "tenant-a"
        assert response_a_again.json()["fence_epoch"] == 3

    with pytest.raises(RecipientResultRejected) as caught:
        await mailbox.receive()

    assert caught.value.verdict.current_epoch == 3
    assert "epoch_advanced" in caught.value.verdict.stale_reasons
    assert fence.delivery_status(delivery_id) == "sent"


@pytest.mark.anyio
async def test_context_switch_waits_for_an_active_dispatch_gate(
    tmp_path,
    verifier: KeycloakAccessTokenVerifier,
    oidc_tokens: dict[str, str],
    verified_contexts: dict[str, VerifiedOIDCContext],
) -> None:
    context_a = verified_contexts["alice"]
    context_b = verified_contexts["bob"]
    policies = PolicyEpochRegistry()
    seed_policy_registry(policies, context_a, context_b)
    fence = SQLiteContextEpochFence(
        tmp_path / "keycloak-active-dispatch.sqlite3",
        verifier.context_binding(context_a),
        fence_key="conversation:keycloak-active-dispatch",
    )
    app = build_app(verifier, fence, policies)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response_a = await request_context(client, oidc_tokens["alice"])
        assert response_a.status_code == 200

        lease = fence.begin_operation("active-oidc-dispatch")
        verdict, delivery_id = fence.enqueue_delivery(
            lease,
            invocation_id="oidc-active-invocation",
            payload_ref="secure-result://active-oidc-dispatch",
        )
        assert verdict.allowed and delivery_id is not None
        assert fence.finish_operation(lease)
        intent = fence.claim_delivery("oidc-active-worker")
        assert intent is not None
        assert fence.begin_delivery(intent).allowed

        # A valid B token cannot enter while A's dispatch gate is unresolved.
        blocked = await request_context(client, oidc_tokens["bob"])
        assert blocked.status_code == 409
        assert blocked.json() == {"error": "context_transition_pending"}
        assert fence.epoch == 1

        assert fence.finish_delivery(intent, outcome="unknown")
        switched = await request_context(client, oidc_tokens["bob"])

    assert switched.status_code == 200
    assert switched.json()["tenant"] == "tenant-b"
    assert switched.json()["fence_epoch"] == 2


@pytest.mark.anyio
async def test_live_policy_epoch_revokes_a_still_valid_bearer_token(
    tmp_path,
    verifier: KeycloakAccessTokenVerifier,
    oidc_tokens: dict[str, str],
    verified_contexts: dict[str, VerifiedOIDCContext],
) -> None:
    context_a = verified_contexts["alice"]
    policies = PolicyEpochRegistry()
    policies.set(context_a, context_a.policy_epoch)
    fence = SQLiteContextEpochFence(
        tmp_path / "keycloak-policy-revision.sqlite3",
        verifier.context_binding(context_a),
        fence_key="conversation:keycloak-policy-revision",
    )
    app = build_app(verifier, fence, policies)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        before = await request_context(client, oidc_tokens["alice"])
        assert before.status_code == 200

        # The JWT remains correctly signed and unexpired. The host's current
        # policy source advances independently, so the stale token is rejected.
        policies.set(context_a, context_a.policy_epoch + 1)
        after = await request_context(client, oidc_tokens["alice"])

    assert after.status_code == 401
    assert after.json() == {"error": "stale_authorization_context"}


@pytest.mark.anyio
async def test_request_without_bearer_token_is_rejected_before_fence_transition(
    tmp_path,
    verifier: KeycloakAccessTokenVerifier,
    verified_contexts: dict[str, VerifiedOIDCContext],
) -> None:
    context_a = verified_contexts["alice"]
    policies = PolicyEpochRegistry()
    policies.set(context_a, context_a.policy_epoch)
    fence = SQLiteContextEpochFence(
        tmp_path / "keycloak-no-token.sqlite3",
        verifier.context_binding(context_a),
        fence_key="conversation:keycloak-no-token",
    )
    app = build_app(verifier, fence, policies)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/context")

    assert response.status_code == 401
    assert response.json() == {"error": "invalid_token"}
    assert fence.epoch == 1
