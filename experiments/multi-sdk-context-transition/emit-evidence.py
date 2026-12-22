"""Verify the three client runs and emit a source-pinned evidence manifest."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import subprocess
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

EXPECTED_PYTHON_COMMIT = "8472c8a24364fe3015cae5948de5f58904edd708"
EXPECTED_TYPESCRIPT_COMMIT = "fae78de4b96fac9a5999e8dbbaf089750e60461f"
EXPECTED_RUST_COMMIT = "f774ca2dc7751f14f4add88c7c1d02b87f15c491"
CLIENTS = ("python", "typescript", "rust")


def git_head(path: Path) -> str:
    return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--python-sdk-root", type=Path, required=True)
    parser.add_argument("--typescript-sdk-root", type=Path, required=True)
    parser.add_argument("--rust-sdk-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    repo_root = args.repo_root.resolve()
    python_root = args.python_sdk_root.resolve()
    typescript_root = args.typescript_sdk_root.resolve()
    rust_root = args.rust_sdk_root.resolve()
    evidence_root = args.output.resolve().parent
    scenario_path = repo_root / "experiments/multi-sdk-context-transition/scenario.json"
    scenario = read_json(scenario_path)

    sdk_commits = {
        "python": git_head(python_root),
        "typescript": git_head(typescript_root),
        "rust": git_head(rust_root),
    }
    expected_commits = {
        "python": EXPECTED_PYTHON_COMMIT,
        "typescript": EXPECTED_TYPESCRIPT_COMMIT,
        "rust": EXPECTED_RUST_COMMIT,
    }
    if sdk_commits != expected_commits:
        raise ValueError(f"SDK source commit mismatch: {sdk_commits!r}")

    python_version = importlib.metadata.version("mcp")
    typescript_package = json.loads(
        (typescript_root / "packages/client/package.json").read_text(encoding="utf-8")
    )
    rust_workspace = tomllib.loads((rust_root / "Cargo.toml").read_text(encoding="utf-8"))
    rust_version = rust_workspace["workspace"]["package"]["version"]

    runs: dict[str, dict[str, Any]] = {}
    for client in CLIENTS:
        run = read_json(evidence_root / f"{client}.json")
        if run.get("status") != "PASS" or run.get("client") != client:
            raise ValueError(f"{client} client did not report PASS")
        if run.get("scenario_id") != scenario["scenario_id"]:
            raise ValueError(f"{client} ran a different scenario")
        if run.get("protocol_revision") != scenario["protocol_revision"]:
            raise ValueError(f"{client} used a different protocol revision")
        if run.get("initial_epoch") != scenario["initial_epoch"]:
            raise ValueError(f"{client} began in an unexpected epoch")
        if run.get("transition_epoch") != scenario["transition_epoch"]:
            raise ValueError(f"{client} ended in an unexpected epoch")
        if run.get("stale_result_rejected") is not True:
            raise ValueError(f"{client} did not reject the stale result")
        if run.get("fresh_result_accepted") is not True:
            raise ValueError(f"{client} did not accept the fresh result")
        if run.get("transport") != "streamable_http":
            raise ValueError(f"{client} did not use Streamable HTTP")
        runs[client] = run

    if runs["python"].get("sdk_commit") != sdk_commits["python"]:
        raise ValueError("Python runner did not report the pinned source commit")
    if runs["python"].get("sdk_version") != python_version:
        raise ValueError("Python SDK version in run does not match installed package metadata")
    if runs["typescript"].get("sdk_commit") != sdk_commits["typescript"]:
        raise ValueError("TypeScript runner did not report the pinned source commit")
    if runs["typescript"].get("sdk_version") != typescript_package["version"]:
        raise ValueError("TypeScript SDK version in run does not match package metadata")
    if runs["rust"].get("sdk_commit") != sdk_commits["rust"]:
        raise ValueError("Rust runner did not report the pinned source commit")
    if runs["rust"].get("sdk_version") != rust_version:
        raise ValueError("Rust SDK version in run does not match Cargo workspace metadata")

    project_paths = [
        "experiments/multi-sdk-context-transition/scenario.json",
        "experiments/multi-sdk-context-transition/server.py",
        "experiments/multi-sdk-context-transition/python_client.py",
        "experiments/multi-sdk-context-transition/typescript-client.external.test.ts",
        "experiments/multi-sdk-context-transition/rust-client/Cargo.toml",
        "experiments/multi-sdk-context-transition/rust-client/src/main.rs",
        "experiments/multi-sdk-context-transition/emit-evidence.py",
        ".github/workflows/context-cross-sdk-assurance.yml",
    ]
    source_hashes = {path: sha256_file(repo_root / path) for path in project_paths}
    manifest = {
        "format": "mcp-release-check.cross-sdk-context-transition-evidence",
        "schema_version": 1,
        "status": "PASS",
        "generated_at": datetime.now(UTC).isoformat(),
        "project_commit": git_head(repo_root),
        "scenario": scenario,
        "sdk_pins": {
            "python": {
                "repository": "modelcontextprotocol/python-sdk",
                "commit": sdk_commits["python"],
                "package_version": python_version,
            },
            "typescript": {
                "repository": "modelcontextprotocol/typescript-sdk",
                "commit": sdk_commits["typescript"],
                "package_version": typescript_package["version"],
            },
            "rust": {
                "repository": "modelcontextprotocol/rust-sdk",
                "commit": sdk_commits["rust"],
                "package_version": rust_version,
            },
        },
        "source_sha256": source_hashes,
        "client_runs": runs,
        "test_case_count": len(runs),
        "limitations": [
            (
                "The fixture is deterministic, local-only, and does not use a production "
                "authorization provider."
            ),
            (
                "The epoch comparison is a host/application-level post-call guard in each runner; "
                "the SDKs do not independently implement this policy."
            ),
            "The probe does not establish a vulnerability, cross-tenant exposure, or prevalence.",
            (
                "This probe does not test concurrent workers, multi-host consistency, durable task "
                "execution, or exactly-once delivery."
            ),
            (
                "The fixture returns a completed stale result after transition; it does not "
                "simulate remote rollback of a tool side effect."
            ),
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "status": manifest["status"],
                "test_case_count": manifest["test_case_count"],
                "sdk_pins": manifest["sdk_pins"],
                "output": str(args.output),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
