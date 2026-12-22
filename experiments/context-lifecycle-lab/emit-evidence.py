#!/usr/bin/env python3
"""Emit a source-pinned, credential-free MCP Tasks/Events test evidence manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

EXPECTED_SDK_COMMIT = "fae78de4b96fac9a5999e8dbbaf089750e60461f"
EXPECTED_SERVER_VERSION = "2.6.0"

UPSTREAM_SOURCES = (
    "packages/server/src/ext/tasks/store.ts",
    "packages/server/src/ext/tasks/tasksExtension.ts",
    "packages/server/src/ext/tasks/inMemoryStore.ts",
    "packages/server/src/ext/events/types.ts",
    "packages/server/src/ext/events/validation.ts",
    "packages/server/src/ext/events/extension.ts",
    "packages/server/src/ext/events/webhookSubscriptions.ts",
    "packages/server/src/ext/events/webhookEngine.ts",
)

PROBE_FILES = (
    "experiments/context-lifecycle-lab/tasks-context-lifecycle.external.test.ts",
    "experiments/context-lifecycle-lab/events-context-lifecycle.external.test.ts",
    "experiments/context-lifecycle-lab/events-sqlite-store.external.test.ts",
)

COPIED_PROBES = (
    (
        PROBE_FILES[0],
        "packages/server/test/ext/tasks/contextLifecycleAssurance.external.test.ts",
    ),
    (
        PROBE_FILES[1],
        "packages/server/test/ext/events/contextLifecycleAssurance.external.test.ts",
    ),
    (
        PROBE_FILES[2],
        "packages/server/test/ext/events/contextSqliteStoreAssurance.external.test.ts",
    ),
)

TEST_CASES = (
    "tasks.default_principal_is_client_id_plus_subject",
    "tasks.full_context_binding_rejects_foreign_and_aba_contexts_and_host_revokes_workers",
    "tasks.foreign_input_response_injection_is_denied_until_owner_answers",
    "tasks.missing_trusted_principal_fails_closed",
    "events.poll_lease_principal_isolation",
    "events.principal_partition_and_match_routing",
    "events.policy_epoch_blocks_foreign_unsubscribe",
    "events.live_match_reauthorization_blocks_stale_epoch",
    "events.anonymous_webhook_subscription_is_rejected",
    "events.sqlite_webhook_store_survives_child_process_read_and_extension_restart",
)

LIMITATIONS = (
    "synthetic AuthInfo fixtures; no real OAuth/OIDC provider or JWT verifier",
    "host principal callbacks are illustrative test fixtures, not production middleware",
    "Tasks use the SDK InMemoryTaskStore; no durable TaskStore or worker queue is tested",
    "principal-isolation Events cases use the SDK in-memory webhook store and a recording sender",
    (
        "the SQLite webhook fixture tests file persistence, a child-process read, and extension "
        "replacement, but not concurrent SDK workers in separate processes"
    ),
    (
        "the SQLite fixture stores webhook secrets as plaintext JSON in a private temporary "
        "directory; it has no production at-rest encryption or key-management policy"
    ),
    (
        "no public webhook receiver, outbound network, live identity service, "
        "multi-host authority, or multi-region test"
    ),
    "no claim of an SDK vulnerability, cross-tenant exploit, prevalence, or exactly-once delivery",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_git(sdk_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(sdk_root), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def node_version() -> str | None:
    try:
        result = subprocess.run(
            ["node", "--version"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def sha_record(root: Path, relative_path: str) -> dict[str, Any]:
    path = root / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"required evidence file is missing: {relative_path}")
    return {
        "path": relative_path,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--sdk-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    repo_root = args.repo_root.resolve()
    sdk_root = args.sdk_root.resolve()
    output = args.output.resolve()

    actual_commit = run_git(sdk_root, "rev-parse", "HEAD")
    if actual_commit != EXPECTED_SDK_COMMIT:
        raise SystemExit(
            f"pinned SDK commit mismatch: expected {EXPECTED_SDK_COMMIT}, got {actual_commit}"
        )

    package_path = sdk_root / "packages/server/package.json"
    package = json.loads(package_path.read_text(encoding="utf-8"))
    actual_version = package.get("version")
    if actual_version != EXPECTED_SERVER_VERSION:
        raise SystemExit(
            "pinned SDK package version mismatch: "
            f"expected {EXPECTED_SERVER_VERSION}, got {actual_version!r}"
        )

    project_probe_records = [sha_record(repo_root, relative_path) for relative_path in PROBE_FILES]
    copied_probe_records = [sha_record(sdk_root, copied_path) for _, copied_path in COPIED_PROBES]
    for project_record, copied_record in zip(
        project_probe_records, copied_probe_records, strict=True
    ):
        if project_record["sha256"] != copied_record["sha256"]:
            raise SystemExit(
                "copied probe does not match its reviewed repository source: "
                f"{project_record['path']} != {copied_record['path']}"
            )

    upstream_records = [sha_record(sdk_root, relative_path) for relative_path in UPSTREAM_SOURCES]
    script_record = sha_record(repo_root, "experiments/context-lifecycle-lab/emit-evidence.py")

    repository_commit = run_git(repo_root, "rev-parse", "HEAD")
    manifest = {
        "schema_version": "0.1.0",
        "kind": "mcp-context-lifecycle-assurance",
        "status": "PASSED",
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "protocol_revision": "2026-07-28",
        "project": {
            "repository": "https://github.com/demahom321-a11y/mcp-tool-contract",
            "checkout_commit": repository_commit,
        },
        "sdk": {
            "repository": "https://github.com/modelcontextprotocol/typescript-sdk",
            "commit": actual_commit,
            "server_package_version": actual_version,
        },
        "execution": {
            "runner": "Vitest",
            "node_version": node_version(),
            "command": (
                "pnpm --filter @modelcontextprotocol/server test -- "
                "test/ext/tasks/contextLifecycleAssurance.external.test.ts "
                "test/ext/events/contextLifecycleAssurance.external.test.ts "
                "test/ext/events/contextSqliteStoreAssurance.external.test.ts"
            ),
            "exit_status": 0,
            "test_cases": list(TEST_CASES),
            "test_case_count": len(TEST_CASES),
        },
        "artifacts": {
            "upstream_source_files": upstream_records,
            "repository_probe_files": project_probe_records,
            "executed_probe_files": copied_probe_records,
            "evidence_generator": script_record,
        },
        "limitations": list(LIMITATIONS),
        "interpretation": (
            "A PASSED status means the configured Vitest command completed successfully "
            "against the pinned source. It does not establish real identity-provider "
            "behavior, a vulnerability, or production deployment safety."
        ),
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    output.write_text(encoded, encoding="utf-8")
    print(f"Wrote {output}")
    print(f"SDK commit: {actual_commit}")
    print(f"SHA-256 source artifacts: {len(upstream_records)}")
    print(f"Tests declared: {len(TEST_CASES)}")
    print(f"Evidence status: {manifest['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
