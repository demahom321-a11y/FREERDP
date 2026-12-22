from __future__ import annotations

import pytest

from mcp_release_check.context_equivalence import (
    AuthorizationContext,
    ContextEquivalenceOracle,
    ContextEquivalencePolicy,
    ContextEquivalenceStatus,
)

SECRET = b"context-equivalence-oracle-test-key-32-bytes"


def context(**changes: object) -> AuthorizationContext:
    values: dict[str, object] = {
        "issuer": "https://identity.example.test/",
        "subject": "user-42",
        "oauth_client_id": "mcp-host",
        "audiences": ("mcp-api",),
        "tenant": "tenant-a",
        "effective_scopes": ("reports:read", "tasks:read"),
        "roles": ("reader",),
        "policy_revision": 7,
    }
    values.update(changes)
    return AuthorizationContext(**values)  # type: ignore[arg-type]


def test_credential_rotation_is_not_an_authorization_context_change() -> None:
    oracle = ContextEquivalenceOracle()

    # Token values, jti, iat and exp are intentionally outside the model.
    first_credential_context = context()
    rotated_credential_context = context(
        audiences=("mcp-api", "mcp-api"),
        effective_scopes=("tasks:read", "reports:read"),
        roles=("reader", "reader"),
    )

    verdict = oracle.compare(first_credential_context, rotated_credential_context)

    assert verdict.status is ContextEquivalenceStatus.EQUIVALENT
    assert verdict.equivalent is True
    assert verdict.changed_dimensions == ()
    assert verdict.unknown_dimensions == ()


@pytest.mark.parametrize(
    ("dimension", "replacement"),
    [
        ("issuer", "https://other-identity.example.test/"),
        ("subject", "user-99"),
        ("oauth_client_id", "another-client"),
        ("audiences", ("different-api",)),
        ("tenant", "tenant-b"),
        ("effective_scopes", ("reports:read",)),
        ("roles", ("admin",)),
        ("policy_revision", 8),
    ],
)
def test_each_authorization_dimension_independently_changes_equivalence(
    dimension: str,
    replacement: object,
) -> None:
    oracle = ContextEquivalenceOracle()

    verdict = oracle.compare(context(), context(**{dimension: replacement}))

    assert verdict.status is ContextEquivalenceStatus.DIFFERENT
    assert verdict.changed_dimensions == (dimension,)
    assert verdict.unknown_dimensions == ()


def test_missing_required_facts_are_indeterminate_not_equal_to_empty() -> None:
    oracle = ContextEquivalenceOracle()
    incomplete = context(effective_scopes=None, roles=None)
    explicitly_empty = context(effective_scopes=(), roles=())

    verdict = oracle.compare(incomplete, explicitly_empty)

    assert verdict.status is ContextEquivalenceStatus.INDETERMINATE
    assert verdict.changed_dimensions == ()
    assert verdict.unknown_dimensions == ("effective_scopes", "roles")


def test_a_known_difference_is_decisive_even_when_another_dimension_is_unknown() -> None:
    oracle = ContextEquivalenceOracle()
    previous = context(tenant=None)
    candidate = context(tenant=None, subject="user-99")

    verdict = oracle.compare(previous, candidate)

    assert verdict.status is ContextEquivalenceStatus.DIFFERENT
    assert verdict.changed_dimensions == ("subject",)
    assert verdict.unknown_dimensions == ("tenant",)


def test_optional_entitlements_and_authentication_context_can_be_policy_relevant() -> None:
    policy = ContextEquivalencePolicy(
        dimensions=(
            *ContextEquivalencePolicy().dimensions,
            "entitlements",
            "authentication_context",
        )
    )
    oracle = ContextEquivalenceOracle(policy)

    incomplete = context()
    candidate = context(
        entitlements=("export:approved",),
        authentication_context=("mfa",),
    )
    assert oracle.compare(incomplete, candidate).status is ContextEquivalenceStatus.INDETERMINATE

    complete = context(
        entitlements=("export:approved",),
        authentication_context=("mfa",),
    )
    changed = context(
        entitlements=("export:denied",),
        authentication_context=("mfa",),
    )
    verdict = oracle.compare(complete, changed)

    assert verdict.status is ContextEquivalenceStatus.DIFFERENT
    assert verdict.changed_dimensions == ("entitlements",)


def test_set_like_dimensions_are_canonicalized_deterministically() -> None:
    first = context(
        audiences=("mcp-api", "reports-api"),
        effective_scopes=("read", "write", "read"),
        roles=("writer", "reader"),
    )
    second = context(
        audiences=("reports-api", "mcp-api"),
        effective_scopes=("write", "read"),
        roles=("reader", "writer"),
    )

    assert first == second
    assert first.audiences == ("mcp-api", "reports-api")
    assert first.effective_scopes == ("read", "write")
    assert first.roles == ("reader", "writer")


def test_fingerprint_is_stable_and_omits_raw_context_values() -> None:
    oracle = ContextEquivalenceOracle()
    first = oracle.fingerprint(context(), secret=SECRET)
    second = oracle.fingerprint(
        context(
            effective_scopes=("tasks:read", "reports:read"),
            roles=("reader",),
        ),
        secret=SECRET,
    )

    assert first == second
    assert len(first) == 64
    assert "user-42" not in first
    assert "tenant-a" not in first
    assert "reports:read" not in first


def test_fingerprint_refuses_to_turn_unknown_dimensions_into_empty_values() -> None:
    oracle = ContextEquivalenceOracle()

    with pytest.raises(ValueError, match="incomplete authorization context"):
        oracle.fingerprint(context(tenant=None), secret=SECRET)


def test_custom_policy_fingerprint_uses_only_selected_dimensions() -> None:
    oracle = ContextEquivalenceOracle(
        ContextEquivalencePolicy(dimensions=("issuer", "subject", "tenant"))
    )
    first = context()
    changed_non_selected_dimension = context(
        effective_scopes=("admin:all",),
        roles=("superuser",),
        policy_revision=999,
    )

    assert oracle.compare(first, changed_non_selected_dimension).status is (
        ContextEquivalenceStatus.EQUIVALENT
    )
    assert oracle.fingerprint(first, secret=SECRET) == oracle.fingerprint(
        changed_non_selected_dimension,
        secret=SECRET,
    )


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"subject": " "}, "subject"),
        ({"audiences": "mcp-api"}, "audiences"),
        ({"effective_scopes": ("read", "")}, "effective_scopes"),
        ({"policy_revision": -1}, "non-negative"),
        ({"policy_revision": True}, "policy_revision"),
    ],
)
def test_invalid_context_facts_are_rejected(kwargs: dict[str, object], error: str) -> None:
    with pytest.raises((TypeError, ValueError), match=error):
        context(**kwargs)


def test_equivalence_policy_rejects_duplicate_or_unknown_dimensions() -> None:
    with pytest.raises(ValueError, match="duplicates"):
        ContextEquivalencePolicy(dimensions=("issuer", "issuer"))
    with pytest.raises(ValueError, match="unsupported"):
        ContextEquivalencePolicy(dimensions=("issuer", "access_token"))  # type: ignore[arg-type]
