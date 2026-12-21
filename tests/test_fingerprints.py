import pytest

from mcp_release_check.fingerprints import context_fingerprint


def test_fingerprint_is_deterministic_for_equivalent_json_objects():
    secret = b"k" * 32
    first = context_fingerprint(
        secret,
        "authorization_context",
        {"sub": "user-1", "scopes": ["read", "write"]},
    )
    second = context_fingerprint(
        secret,
        "authorization_context",
        {"scopes": ["read", "write"], "sub": "user-1"},
    )
    assert first == second
    assert len(first) == 64
    assert first == first.lower()


def test_fingerprint_is_domain_separated_by_context_dimension():
    secret = b"k" * 32
    auth = context_fingerprint(secret, "authorization_context", {"id": "same"})
    server = context_fingerprint(secret, "server_identity", {"id": "same"})
    catalog = context_fingerprint(secret, "tool_catalog", {"id": "same"})
    assert len({auth, server, catalog}) == 3


def test_fingerprint_requires_a_strong_key_and_finite_json_values():
    with pytest.raises(ValueError, match="32 bytes"):
        context_fingerprint(b"short", "authorization_context", {"sub": "user"})
    with pytest.raises(ValueError, match="finite JSON"):
        context_fingerprint(b"k" * 32, "tool_catalog", {"bad": float("nan")})
    with pytest.raises(ValueError, match="unsupported"):
        context_fingerprint(b"k" * 32, "access_token", "never-store")  # type: ignore[arg-type]
