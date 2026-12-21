import hashlib  # noqa: I001
import json
from pathlib import Path

import pytest

from mcp_release_check.cli import main
from mcp_release_check.transitions import (
    evaluate_context_transition_run,
    load_context_transition_run,
)


SCOPES = ("private", "public")
IDENTITY_RELATIONS = ("same", "different")
FRESH_STATES = (False, True)


def valid_run() -> dict:
    cases = []
    for scope in SCOPES:
        for relation in IDENTITY_RELATIONS:
            for fresh_write in FRESH_STATES:
                state = "stale"
                cases.append(
                    {
                        "case_id": (
                            f"{scope}/{relation}/{'fresh' if fresh_write else 'none'}"
                        ),
                        "cache_scope": scope,
                        "server_identity_relation": relation,
                        "fresh_write_before_stale": fresh_write,
                        "pre_reset_generation": 0,
                        "post_reset_generation": 0,
                        "fresh_write_visible_before_stale": fresh_write,
                        "value_after_stale_write": state,
                    }
                )
    return {
        "format": "mcp-release-check.context-transition-run",
        "schema_version": 1,
        "scenario": "reconnect-stale-write",
        "capture_method": "internal-coordinator-test",
        "adapter": {
            "package": "@modelcontextprotocol/client",
            "version": "2.6.0",
            "repository": "https://github.com/modelcontextprotocol/typescript-sdk",
            "source_commit": "be37b5cdb5842d3ba256162956489f1fdc06ab3a",
        },
        "source_artifacts": {
            "sdk_source": {
                "path": "vendor/typescript-sdk/packages/client/src/client/responseCache.ts",
                "sha256": "a" * 64,
            },
            "harness": {
                "path": "experiments/context-transition-lab/ts-sdk-response-cache.test.ts",
                "sha256": "b" * 64,
            },
        },
        "cases": cases,
        "controls": {
            "fresh_write": {"generation": 0, "value_visible": True},
            "invalidation": {
                "generation_before": 0,
                "generation_after": 1,
                "stale_value_visible": False,
            },
        },
        "limitations": [
            "Test uses the SDK's internal cache coordinator and an in-memory store.",
            "It is not a full Streamable HTTP reconnect or application authorization test.",
        ],
    }


def write_run(path: Path, run: dict) -> Path:
    path.write_text(json.dumps(run), encoding="utf-8")
    return path


def test_reconnect_stale_write_is_reported_with_narrow_scope():
    report = evaluate_context_transition_run(valid_run())

    assert report["status"] == "OBSERVED_VIOLATION"
    assert report["summary"] == {
        "expected_cases": 8,
        "observed_cases": 8,
        "coverage_complete": True,
        "stale_values_observed": 8,
        "generation_values_reused": 8,
        "cross_identity_cases_observed": 4,
        "fresh_values_overwritten": 4,
        "affected_cache_scopes": ["private", "public"],
        "fresh_write_control_passed": True,
        "invalidation_control_passed": True,
    }
    assert {item["id"] for item in report["findings"]} == {
        "MCTE-TS-001",
        "MCTE-TS-002",
    }
    assert any("not by itself proof" in item for item in report["limitations"])


def test_no_stale_value_observed_is_not_reported_as_a_violation():
    run = valid_run()
    for case in run["cases"]:
        case["post_reset_generation"] = 1
        case["value_after_stale_write"] = (
            "fresh" if case["fresh_write_before_stale"] else "missing"
        )

    report = evaluate_context_transition_run(run)

    assert report["status"] == "NO_VIOLATION_OBSERVED"
    assert report["summary"]["stale_values_observed"] == 0
    assert report["findings"] == []


def test_incomplete_matrix_is_indeterminate_not_green():
    run = valid_run()
    run["cases"].pop()

    report = evaluate_context_transition_run(run)

    assert report["status"] == "INDETERMINATE"
    assert report["summary"]["coverage_complete"] is False


def test_duplicate_matrix_key_is_indeterminate():
    run = valid_run()
    run["cases"][-1]["server_identity_relation"] = run["cases"][0][
        "server_identity_relation"
    ]
    run["cases"][-1]["cache_scope"] = run["cases"][0]["cache_scope"]
    run["cases"][-1]["fresh_write_before_stale"] = run["cases"][0][
        "fresh_write_before_stale"
    ]

    report = evaluate_context_transition_run(run)

    assert report["status"] == "INDETERMINATE"


def test_failed_negative_control_is_indeterminate():
    run = valid_run()
    run["controls"]["invalidation"]["generation_after"] = 0

    report = evaluate_context_transition_run(run)

    assert report["status"] == "INDETERMINATE"
    assert report["summary"]["invalidation_control_passed"] is False


def test_bundle_rejects_unexpected_fields_including_raw_secrets(tmp_path):
    run = valid_run()
    run["access_token"] = "must-never-be-in-the-evidence-bundle"
    path = write_run(tmp_path / "run.json", run)

    with pytest.raises(ValueError, match="(?i)additional properties"):
        load_context_transition_run(path)


def test_source_artifact_hashes_can_be_recomputed_from_a_local_root(tmp_path):
    source = tmp_path / "vendor" / "typescript-sdk" / "packages" / "client" / "src"
    source.mkdir(parents=True)
    source_file = source / "responseCache.ts"
    source_file.write_text("export const fixture = true;\n", encoding="utf-8")

    harness = tmp_path / "experiments" / "context-transition-lab"
    harness.mkdir(parents=True)
    harness_file = harness / "ts-sdk-response-cache.test.ts"
    harness_file.write_text("describe('fixture', () => {});\n", encoding="utf-8")

    run = valid_run()
    run["source_artifacts"]["sdk_source"]["sha256"] = hashlib.sha256(
        source_file.read_bytes()
    ).hexdigest()
    run["source_artifacts"]["harness"]["sha256"] = hashlib.sha256(
        harness_file.read_bytes()
    ).hexdigest()

    report = evaluate_context_transition_run(run, source_root=tmp_path)

    assert report["provenance_status"] == "VERIFIED"


def test_source_artifact_hash_mismatch_is_rejected(tmp_path):
    source = tmp_path / "responseCache.ts"
    source.write_text("different source\n", encoding="utf-8")
    harness = tmp_path / "harness.ts"
    harness.write_text("harness\n", encoding="utf-8")

    run = valid_run()
    run["source_artifacts"]["sdk_source"]["path"] = "responseCache.ts"
    run["source_artifacts"]["harness"]["path"] = "harness.ts"

    with pytest.raises(ValueError, match="does not match"):
        evaluate_context_transition_run(run, source_root=tmp_path)


def test_source_artifact_path_cannot_escape_root(tmp_path):
    run = valid_run()
    run["source_artifacts"]["sdk_source"]["path"] = "../outside.ts"

    with pytest.raises(ValueError, match="safe relative path"):
        evaluate_context_transition_run(run, source_root=tmp_path)


def test_context_transition_cli_writes_json_and_returns_observed_exit_code(tmp_path):
    bundle = write_run(tmp_path / "run.json", valid_run())
    report_path = tmp_path / "report.json"

    code = main(
        [
            "verify-context-transition",
            str(bundle),
            "--format",
            "json",
            "--output",
            str(report_path),
        ]
    )

    assert code == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "OBSERVED_VIOLATION"


def test_context_transition_cli_returns_indeterminate_exit_code(tmp_path):
    run = valid_run()
    run["cases"].pop()
    bundle = write_run(tmp_path / "partial.json", run)

    code = main(["verify-context-transition", str(bundle)])

    assert code == 2
