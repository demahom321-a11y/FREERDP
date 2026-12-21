"""Evidence-aware verification for MCP context-transition experiments.

This module verifies bounded, local evidence bundles. It does not connect to MCP
servers, inspect credentials, or infer cross-principal disclosure from a cache
coordinator trace alone.
"""

from __future__ import annotations  # noqa: I001

import hashlib
import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from mcp_release_check.loader import _read_json

_SCHEMA = json.loads(
    files("mcp_release_check.schemas")
    .joinpath("context-transition-run.schema.json")
    .read_text(encoding="utf-8")
)
Draft202012Validator.check_schema(_SCHEMA)

_EXPECTED_CASES = {
    (scope, identity_relation, fresh_write)
    for scope in ("private", "public")
    for identity_relation in ("same", "different")
    for fresh_write in (False, True)
}


def load_context_transition_run(path: str | Path) -> dict[str, Any]:
    """Load and validate one bounded context-transition evidence bundle."""
    source = Path(path)
    value, _raw = _read_json(source)
    if not isinstance(value, dict):
        raise ValueError(f"{source}: context-transition bundle must be a JSON object")

    validator = Draft202012Validator(_SCHEMA)
    errors = sorted(
        validator.iter_errors(value),
        key=lambda error: (list(error.absolute_path), error.message),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "$"
        raise ValueError(
            f"{source}: invalid context-transition bundle at {location}: {error.message}"
        )
    return value


def _verify_source_artifacts(
    bundle: dict[str, Any], source_root: str | Path | None
) -> tuple[str, list[str]]:
    artifacts = bundle["source_artifacts"]
    if source_root is None:
        return "DECLARED_ONLY", [
            "Source and harness SHA-256 values are declared in the bundle but were not recomputed."
        ]

    root = Path(source_root).resolve(strict=True)
    verified: list[str] = []
    for label, item in artifacts.items():
        relative = Path(item["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"source_artifacts.{label}.path must be a safe relative path")
        candidate = (root / relative).resolve(strict=True)
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"source_artifacts.{label}.path escapes --source-root") from exc
        if not candidate.is_file():
            raise ValueError(f"source_artifacts.{label}.path is not a regular file")
        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if digest != item["sha256"]:
            raise ValueError(
                f"source_artifacts.{label}.sha256 does not match the supplied source file"
            )
        verified.append(label)
    return "VERIFIED", [f"Recomputed SHA-256 for: {', '.join(sorted(verified))}."]


def evaluate_context_transition_run(
    bundle: dict[str, Any], *, source_root: str | Path | None = None
) -> dict[str, Any]:
    """Evaluate the reconnect stale-write matrix without overstating its scope."""
    provenance_status, provenance_notes = _verify_source_artifacts(bundle, source_root)

    cases = bundle["cases"]
    by_key: dict[tuple[str, str, bool], dict[str, Any]] = {}
    duplicate_cases: list[str] = []
    for case in cases:
        key = (
            case["cache_scope"],
            case["server_identity_relation"],
            case["fresh_write_before_stale"],
        )
        if key in by_key:
            duplicate_cases.append(case["case_id"])
        else:
            by_key[key] = case

    missing = _EXPECTED_CASES - set(by_key)
    unexpected = set(by_key) - _EXPECTED_CASES
    coverage_complete = not missing and not unexpected and not duplicate_cases

    controls = bundle["controls"]
    fresh_control_ok = controls["fresh_write"]["value_visible"] is True
    invalidation_control_ok = (
        controls["invalidation"]["generation_after"]
        > controls["invalidation"]["generation_before"]
        and controls["invalidation"]["stale_value_visible"] is False
    )

    invalid_observations: list[str] = []
    reused_generation_cases: list[str] = []
    stale_value_cases: list[str] = []
    cross_identity_cases: list[str] = []
    overwritten_fresh_cases: list[str] = []

    for case in cases:
        expected_fresh_visibility = case["fresh_write_before_stale"]
        if case["fresh_write_visible_before_stale"] is not expected_fresh_visibility:
            invalid_observations.append(
                f"{case['case_id']}: fresh-write precondition was not observed as expected"
            )

        if case["pre_reset_generation"] == case["post_reset_generation"]:
            reused_generation_cases.append(case["case_id"])

        if case["value_after_stale_write"] == "stale":
            stale_value_cases.append(case["case_id"])
            if case["server_identity_relation"] == "different":
                cross_identity_cases.append(case["case_id"])
            if case["fresh_write_before_stale"]:
                overwritten_fresh_cases.append(case["case_id"])

        if case["fresh_write_before_stale"] and case["value_after_stale_write"] == "missing":
            invalid_observations.append(
                f"{case['case_id']}: the fresh control value disappeared before the stale write"
            )

    if duplicate_cases:
        invalid_observations.append(
            f"duplicate matrix cases: {', '.join(sorted(duplicate_cases))}"
        )
    if unexpected:
        invalid_observations.append(f"unexpected matrix keys: {sorted(unexpected)!r}")

    if not coverage_complete or not fresh_control_ok or not invalidation_control_ok:
        status = "INDETERMINATE"
    elif invalid_observations:
        status = "INDETERMINATE"
    elif stale_value_cases:
        status = "OBSERVED_VIOLATION"
    elif reused_generation_cases:
        status = "INDETERMINATE"
        invalid_observations.append(
            "A pre-reset generation value was reused, but the stale value was not observed "
            "in the cache read; the effect is not established by this run."
        )
    else:
        status = "NO_VIOLATION_OBSERVED"

    findings: list[dict[str, Any]] = []
    if reused_generation_cases:
        findings.append(
            {
                "id": "MCTE-TS-001",
                "level": "warning",
                "title": "A cache generation value was reused across connection reset",
                "message": (
                    f"{len(reused_generation_cases)} of {len(cases)} cases reused the "
                    "pre-reset generation value after reset."
                ),
                "evidence_cases": sorted(reused_generation_cases),
            }
        )
    if stale_value_cases:
        findings.append(
            {
                "id": "MCTE-TS-002",
                "level": "warning",
                "title": "A stale pre-reset cache write became observable after reconnect",
                "message": (
                    f"{len(stale_value_cases)} of {len(cases)} cases returned the stale "
                    "pre-reset value after the write. This is coordinator-level evidence, "
                    "not by itself proof of cross-principal data disclosure."
                ),
                "evidence_cases": sorted(stale_value_cases),
            }
        )

    summary = {
        "expected_cases": len(_EXPECTED_CASES),
        "observed_cases": len(cases),
        "coverage_complete": coverage_complete,
        "stale_values_observed": len(stale_value_cases),
        "generation_values_reused": len(reused_generation_cases),
        "cross_identity_cases_observed": len(cross_identity_cases),
        "fresh_values_overwritten": len(overwritten_fresh_cases),
        "affected_cache_scopes": sorted(
            {
                case["cache_scope"]
                for case in cases
                if case["case_id"] in stale_value_cases
            }
        ),
        "fresh_write_control_passed": fresh_control_ok,
        "invalidation_control_passed": invalidation_control_ok,
    }

    limitations = list(bundle["limitations"])
    limitations.extend(provenance_notes)
    if invalid_observations:
        limitations.extend(invalid_observations)
    limitations.append(
        "An internal cache-coordinator observation does not establish that an application "
        "exposed the cached value to an unauthorized principal."
    )

    return {
        "format": "mcp-release-check.context-transition-verdict",
        "schema_version": 1,
        "status": status,
        "scenario": bundle["scenario"],
        "adapter": bundle["adapter"],
        "source_artifacts": bundle["source_artifacts"],
        "provenance_status": provenance_status,
        "summary": summary,
        "findings": findings,
        "limitations": limitations,
    }


def render_context_transition_text(report: dict[str, Any]) -> str:
    """Render a stable human-readable summary."""
    summary = report["summary"]
    lines = [
        f"MCP Context Transition Assurance: {report['status']}",
        f"Scenario: {report['scenario']}",
        (
            f"Adapter: {report['adapter']['package']} "
            f"{report['adapter']['version']} "
            f"({report['adapter']['source_commit'][:12]})"
        ),
        f"Source provenance: {report['provenance_status']}",
        (
            f"Matrix: {summary['observed_cases']}/{summary['expected_cases']} cases; "
            f"coverage {'complete' if summary['coverage_complete'] else 'incomplete'}"
        ),
        f"Stale values observed: {summary['stale_values_observed']}",
        f"Cross-identity cases observed: {summary['cross_identity_cases_observed']}",
        f"Fresh values overwritten: {summary['fresh_values_overwritten']}",
    ]
    if report["findings"]:
        lines.append("Findings:")
        for finding in report["findings"]:
            lines.append(
                f"  {finding['id']} [{finding['level']}]: "
                f"{finding['title']} - {finding['message']}"
            )
    else:
        lines.append("No stale-write finding was observed in the analyzed scenario matrix.")
    if report["limitations"]:
        lines.append("Scope and limitations:")
        lines.extend(f"  - {item}" for item in report["limitations"])
    return "\n".join(lines)


def render_context_transition_json(report: dict[str, Any]) -> str:
    """Render a deterministic JSON report."""
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
