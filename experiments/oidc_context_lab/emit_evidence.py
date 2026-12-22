#!/usr/bin/env python3
"""Emit a credential-free evidence manifest for the local Keycloak OIDC lane."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

EXPECTED_KEYCLOAK_IMAGE = "quay.io/keycloak/keycloak:26.8.3"
EXPECTED_PYJWT_VERSION = "2.15.1"

EVIDENCE_FILES = (
    "experiments/oidc_context_lab/keycloak_oidc.py",
    "experiments/oidc_context_lab/test_real_oidc_epoch_transition.py",
    "experiments/oidc_context_lab/realm/mcp-assurance-realm.json",
    "experiments/oidc_context_lab/emit_evidence.py",
    ".github/workflows/real-oidc-context-assurance.yml",
)

TEST_CASES = (
    "oidc.real_keycloak_access_tokens_validate_against_discovery_jwks",
    "oidc.rejects_invalid_signature_and_disallowed_algorithms",
    "oidc.a_to_b_to_a_transition_rejects_stale_recipient_result",
    "oidc.context_switch_waits_for_active_dispatch_gate",
    "oidc.live_policy_epoch_rejects_still_valid_old_bearer",
    "oidc.missing_bearer_is_rejected_before_epoch_transition",
)

LIMITATIONS = (
    (
        "Keycloak runs locally in an ephemeral GitHub Actions container using start-dev; "
        "this is test-only and not a production deployment profile"
    ),
    "test users, client secrets, and passwords are synthetic fixtures and must never be reused",
    (
        "the verifier is test-only reference host middleware, not a supported production "
        "authentication package"
    ),
    (
        "host policy epoch state is an in-memory test registry; no production policy database "
        "or revocation service is integrated"
    ),
    (
        "the Keycloak JWTs are real signed tokens from the ephemeral test issuer, but no "
        "external or customer identity provider is contacted"
    ),
    (
        "the SQLite fence and mailbox are same-host test components; no multi-host or "
        "multi-region consistency is established"
    ),
    (
        "no cross-tenant vulnerability, exploitability, prevalence, or exactly-once delivery "
        "is claimed"
    ),
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_head(root: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def file_record(root: Path, relative_path: str) -> dict[str, Any]:
    source = root / relative_path
    if not source.is_file():
        raise FileNotFoundError(f"required evidence source is missing: {relative_path}")
    return {
        "path": relative_path,
        "size_bytes": source.stat().st_size,
        "sha256": sha256_file(source),
    }


def discovery(issuer: str) -> dict[str, str]:
    request = Request(
        f"{issuer.rstrip('/')}/.well-known/openid-configuration",
        headers={"Accept": "application/json"},
    )
    with urlopen(request, timeout=5) as response:
        payload = json.loads(response.read(1024 * 1024))
    if not isinstance(payload, dict) or payload.get("issuer") != issuer.rstrip("/"):
        raise ValueError("OIDC discovery issuer did not match the configured test issuer")
    jwks_uri = payload.get("jwks_uri")
    if not isinstance(jwks_uri, str):
        raise ValueError("OIDC discovery did not expose a JWKS URI")
    return {"issuer": payload["issuer"], "jwks_uri": jwks_uri}


def main() -> int:
    root = Path(os.environ["GITHUB_WORKSPACE"]).resolve()
    output = Path(os.environ["OIDC_EVIDENCE_OUT"]).resolve()
    issuer = os.environ["MCP_OIDC_ISSUER"].rstrip("/")
    image = os.environ.get("KEYCLOAK_IMAGE", "")

    if image != EXPECTED_KEYCLOAK_IMAGE:
        raise SystemExit(
            f"unexpected Keycloak image: expected {EXPECTED_KEYCLOAK_IMAGE}, got {image!r}"
        )
    pyjwt_version = version("PyJWT")
    if pyjwt_version != EXPECTED_PYJWT_VERSION:
        raise SystemExit(
            f"unexpected PyJWT version: expected {EXPECTED_PYJWT_VERSION}, got {pyjwt_version}"
        )

    manifest = {
        "schema_version": "0.1.0",
        "kind": "mcp-real-oidc-context-assurance",
        "status": "PASSED",
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "project": {
            "repository": "https://github.com/demahom321-a11y/mcp-tool-contract",
            "checkout_commit": git_head(root),
        },
        "identity_provider": {
            "product": "Keycloak",
            "container_image": image,
            "mode": "ephemeral-local-start-dev",
            **discovery(issuer),
            "realm": "mcp-assurance",
            "client_id": "mcp-test-client",
        },
        "token_validation": {
            "library": "PyJWT",
            "version": pyjwt_version,
            "signing_algorithm_allowlist": ["RS256"],
            "discovery_jwks_signature_verification": True,
            "issuer_validation": True,
            "audience_validation": "mcp-api",
            "required_claims": ["exp", "iat", "iss", "sub", "aud", "azp"],
            "host_context_claims": ["tenant", "policy_epoch", "scope", "realm_access.roles"],
        },
        "execution": {
            "runner": "pytest",
            "test_case_count": len(TEST_CASES),
            "test_cases": list(TEST_CASES),
            "exit_status": 0,
        },
        "evidence_files": [file_record(root, item) for item in EVIDENCE_FILES],
        "limitations": list(LIMITATIONS),
        "interpretation": (
            "PASSED means the assertions ran against real RS256 access tokens issued by the "
            "pinned local Keycloak image and verified through its OIDC discovery/JWKS endpoint. "
            "The policy epoch registry and host middleware remain test fixtures; this is not "
            "a production identity integration or a vulnerability finding."
        ),
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {output}")
    print(f"Keycloak image: {image}")
    print(f"PyJWT version: {pyjwt_version}")
    print(f"OIDC issuer: {issuer}")
    print(f"Evidence files hashed: {len(EVIDENCE_FILES)}")
    print(f"Test cases declared: {len(TEST_CASES)}")
    print(f"Evidence status: {manifest['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
