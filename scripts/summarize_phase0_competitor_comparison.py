"""Validate and hash the raw artifacts from the Phase 0 competitor comparison."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Required JSON artifact is unreadable: {path}: {exc}") from exc


def _statuses(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        status = value.get("status")
        if isinstance(status, str):
            found.append(status)
        for child in value.values():
            found.extend(_statuses(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_statuses(child))
    return found


def _artifact_records(root: Path) -> list[dict[str, object]]:
    records = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative_path = path.relative_to(root)
        # Keep the manifest aligned with the visible files uploaded by
        # actions/upload-artifact. Hidden working state (notably RugSnare's
        # .rugsnare directory) is intentionally not exported.
        if path.name == "manifest.json" or any(
            part.startswith(".") for part in relative_path.parts
        ):
            continue
        data = path.read_bytes()
        records.append(
            {
                "path": path.relative_to(root).as_posix(),
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return records


def build_manifest(root: Path) -> dict[str, object]:
    codes = _load_json(root / "exit-codes.json")
    required_codes = {
        "conformance": 0,
        "mcpjam_tenant_a": 0,
        "mcpjam_tenant_b": 0,
        "rugsnare_scan": 0,
        "rugsnare_diff": 1,
    }
    for name, expected in required_codes.items():
        actual = codes.get(name)
        if actual != expected:
            raise SystemExit(
                f"Unexpected {name} exit code: expected {expected}, received {actual!r}"
            )

    mcpjam_a = _load_json(root / "mcpjam" / "tenant-a.json")
    mcpjam_b = _load_json(root / "mcpjam" / "tenant-b.json")
    if mcpjam_a.get("outcome") != "passed" or mcpjam_b.get("outcome") != "passed":
        raise SystemExit("MCPJam did not report a passed outcome for both fixture principals.")

    rug_scan = _load_json(root / "rugsnare" / "scan-tenant-a.json")
    if rug_scan.get("committed") is not True:
        raise SystemExit("RugSnare did not save its tenant-A baseline.")

    rug_diff = _load_json(root / "rugsnare" / "diff-tenant-b.json")
    rug_statuses = _statuses(rug_diff)
    if not any(status in {"DRIFT", "NEW", "REMOVED"} for status in rug_statuses):
        raise SystemExit("RugSnare did not report the expected tenant-specific catalog drift.")

    oracle = _load_json(root / "oracle" / "oracle-capture.json")
    if oracle.get("status") != "PASS":
        raise SystemExit("The local Cache Boundary Lab oracle did not pass.")
    if oracle.get("oracle", {}).get("status") != "PUBLIC_VARIANCE_DETECTED":
        raise SystemExit("The oracle did not detect the expected public-response variance.")
    if oracle.get("redis_cross_principal_public_replay") is not True:
        raise SystemExit("The shared Redis replay was not observed.")
    if oracle.get("replay_did_not_reach_server") is not True:
        raise SystemExit("The cached cross-principal replay triggered a new server request.")
    private_isolation = oracle.get("private_scope_isolation")
    if not isinstance(private_isolation, dict) or private_isolation.get("pass") is not True:
        raise SystemExit("The shared fixture did not prove private-scope isolation.")
    if private_isolation.get("cross_principal_replay") is not False:
        raise SystemExit("A private response was replayed across principals.")
    if private_isolation.get("tenant_b_received_own_response") is not True:
        raise SystemExit("Tenant B did not receive its own private response.")
    if private_isolation.get("same_principal_cache_hit_avoided_server_call") is not True:
        raise SystemExit("The private same-principal cache-hit control did not pass.")
    private_call_delta = private_isolation.get("server_call_delta")
    if not isinstance(private_call_delta, dict) or any(
        private_call_delta.get(name, 0) <= 0
        for name in ("private_tenant_a", "private_tenant_b")
    ):
        raise SystemExit("Both principals must reach the server for their private response.")

    environment = _load_json(root / "environment.json")
    records = _artifact_records(root)
    if not records:
        raise SystemExit("No raw comparison artifacts were produced.")

    return {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "git_sha": os.environ.get("GITHUB_SHA"),
        "protocol_revision": "2026-07-28",
        "pinned_tools": {
            "mcp_python_sdk": "2.4.0",
            "mcp_conformance": "0.2.0",
            "mcpjam_cli": "7.4.0",
            "rugsnare": "1.8.0",
        },
        "environment": environment,
        "coverage_matrix": [
            {
                "tool": "MCP Conformance 0.2.0",
                "coverage_type": "native",
                "coverage": (
                    "SEP-2549 cache-hint presence, TTL validity, scope validity, "
                    "and wire-schema validation"
                ),
                "principal_differential": "not exercised by the selected caching scenario",
            },
            {
                "tool": "MCPJam CLI 7.4.0",
                "coverage_type": "native",
                "coverage": (
                    "cache-hint coverage, valid values, and page-to-page cacheScope "
                    "consistency, run separately for each principal"
                ),
                "cache_hit_provenance": "not emitted by the selected CLI checks; not measured",
            },
            {
                "tool": "RugSnare 1.8.0",
                "coverage_type": "native",
                "coverage": (
                    "tenant-A baseline compared with tenant-B tool catalog; NEW and "
                    "REMOVED definitions reported"
                ),
                "cache_scope_semantics": "not measured by this native interface",
            },
            {
                "tool": "Cache Boundary Lab Oracle",
                "coverage_type": "custom",
                "coverage": (
                    "verified-principal public response variance, shared Redis "
                    "cross-principal replay, and private response partition isolation"
                ),
                "private_scope_isolation": "verified across two principals in the shared fixture",
                "production_validation": "synthetic fixture only",
            },
        ],
        "artifact_export": {
            "hidden_files_included": False,
            "hidden_internal_state_excluded": [".rugsnare/"],
            "manifest_excludes_itself": True,
        },
        "fixture": {
            "transport": "Streamable HTTP",
            "public_endpoint": "/conformance/mcp",
            "authenticated_endpoint": "/auth/mcp",
            "private_scope_response": "resources/read phase0://resource/private",
            "private_scope": "private",
            "principals": 2,
            "credential_type": "synthetic bearer tokens mapped by a fixture TokenVerifier",
            "tool_listing_pages": 2,
            "shared_store": "disposable Redis service",
            "production_data_or_credentials": False,
        },
        "native_results": {
            "mcp_conformance": {
                "exit_code": codes["conformance"],
                "scope": "SEP-2549 cache hints on the unauthenticated public fixture endpoint",
                "principal_differential": "not exercised by this CLI scenario",
            },
            "mcpjam": {
                "tenant_a_outcome": mcpjam_a.get("outcome"),
                "tenant_b_outcome": mcpjam_b.get("outcome"),
                "checks": [
                    "modern-cache-hint-coverage",
                    "modern-cache-hint-values-valid",
                    "modern-cache-scope-stable-across-pages",
                ],
                "cross_principal_shared_store_replay": "not exercised by these native checks",
            },
            "rugsnare": {
                "tenant_a_baseline_committed": rug_scan.get("committed"),
                "tenant_b_diff_exit_code": codes["rugsnare_diff"],
                "observed_statuses": sorted(set(rug_statuses)),
                "scope": "tool-catalog contract drift, not cacheScope semantics",
            },
        },
        "cache_boundary_lab_result": {
            "oracle_status": oracle["oracle"]["status"],
            "shared_redis_cross_principal_replay": oracle["redis_cross_principal_public_replay"],
            "replay_avoided_a_new_server_request": oracle["replay_did_not_reach_server"],
            "private_scope_isolation_pass": private_isolation["pass"],
            "private_scope_cross_principal_replay": private_isolation["cross_principal_replay"],
            "private_scope_server_call_delta": private_call_delta,
            "private_scope_same_principal_cache_hit_avoided_server_call": (
                private_isolation["same_principal_cache_hit_avoided_server_call"]
            ),
            "invalid_bearer_http_status": oracle["invalid_bearer_http_status"],
        },
        "interpretation": [
            (
                "The tools are exercised through their own pinned CLI entrypoints; "
                "the run does not pretend their checks are interchangeable."
            ),
            (
                "Conformance uses the fixture's unauthenticated invariant endpoint "
                "because the selected caching scenario has no bearer-token option."
            ),
            (
                "MCPJam validates native cache hints and page-scope consistency "
                "independently for each authenticated principal; it does not compare "
                "the principals through a shared persistent store."
            ),
            (
                "RugSnare reports tool-definition drift between the tenant-A baseline "
                "and tenant-B live catalog; this is not a cacheScope verdict."
            ),
            (
                "The Cache Boundary Lab oracle separately compares verified fixture "
                "principals, proves the shared-public Redis replay, and verifies that "
                "private resources stay partitioned while same-principal private hits "
                "avoid another server request."
            ),
            (
                "All identities, responses, and credentials are synthetic. This does "
                "not establish a production data leak or a vulnerability in any "
                "competitor."
            ),
        ],
        "exit_codes": codes,
        "artifacts": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    manifest = build_manifest(args.results)
    path = args.results / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Validated comparison manifest: {path}")
    print(f"Hashed raw artifacts: {len(manifest['artifacts'])}")


if __name__ == "__main__":
    main()
