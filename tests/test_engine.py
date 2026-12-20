import json
from copy import deepcopy

from mcp_release_check.engine import compare_snapshots
from mcp_release_check.loader import parse_snapshot
from mcp_release_check.reporting import render_json, render_sarif, render_text


def snapshot(
    *,
    protocol="2026-07-28",
    schema=None,
    output_schema=None,
    complete=True,
    server_version="1.0.0",
):
    input_schema = schema or {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    }
    tool = {"name": "search", "inputSchema": input_schema}
    if output_schema is not None:
        tool["outputSchema"] = output_schema
    document = {
        "schema_version": 1,
        "context": {
            "server_identity": "fixture://search",
            "server_version": server_version,
            "protocol_version": protocol,
            "client": {
                "name": "fixture-client",
                "version": "1.0.0",
                "capabilities": {},
            },
            "transport": "stdio",
            "authorization": {
                "profile_id": "public-fixture",
                "fingerprint": "sha256:fixture-profile",
            },
            "capture": {"layer": "wire", "catalog_complete": complete},
        },
        "tools": [tool],
    }
    return parse_snapshot(document)


def profile(*, examples=None, required=None, complete=True, examples_complete=True):
    return {
        "consumer": "fixture-consumer",
        "required_tools": required or [],
        "required_tools_complete": complete,
        "input_examples": examples or [],
        "input_examples_complete": examples_complete,
    }


def evidence_request(report, trigger):
    return next(item for item in report.next_evidence if item["trigger"] == trigger)


def test_protocol_era_difference_is_indeterminate_not_a_server_break():
    baseline = snapshot(
        protocol="2025-11-25",
        output_schema={"type": "object", "properties": {"result": {"type": "string"}}},
    )
    candidate = snapshot(protocol="2026-07-28")
    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "INDETERMINATE"
    assert "protocol_version_mismatch" in report.blockers
    assert any(item.rule_id == "MRC-EVIDENCE-003" for item in report.findings)
    request = evidence_request(report, "protocol_version_mismatch")
    assert "revision" in request["action"]


def test_previously_accepted_consumer_input_rejected_by_candidate_is_breaking():
    baseline = snapshot()
    candidate = snapshot(
        server_version="1.1.0",
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
            },
            "required": ["query", "limit"],
            "additionalProperties": False,
        },
    )
    consumer = profile(
        examples=[{"id": "known-query", "tool": "search", "input": {"query": "mcp"}}]
    )

    report = compare_snapshots(baseline, candidate, consumer)

    assert report.status == "BREAKING"
    finding = next(item for item in report.findings if item.rule_id == "MRC-COMPAT-003")
    assert finding.evidence["baseline_accepted"] is True
    assert finding.evidence["candidate_accepted"] is False


def test_incomplete_candidate_catalog_cannot_prove_tool_removal():
    baseline = snapshot()
    candidate = snapshot(complete=False)
    candidate["tools"] = {}

    consumer = profile(required=["search"])
    report = compare_snapshots(baseline, candidate, consumer)

    assert report.status == "INDETERMINATE"
    assert report.comparable is True
    assert any(item.rule_id == "MRC-EVIDENCE-001" for item in report.findings)
    assert not any(item.rule_id == "MRC-COMPAT-001" for item in report.findings)


def test_required_tool_removed_from_complete_catalog_is_breaking():
    baseline = snapshot()
    candidate = snapshot(server_version="1.1.0")
    candidate["tools"] = {}

    report = compare_snapshots(
        baseline,
        candidate,
        profile(required=["search"]),
    )

    assert report.status == "BREAKING"
    assert any(item.rule_id == "MRC-COMPAT-001" for item in report.findings)


def test_identical_snapshots_return_no_break_found():
    baseline = snapshot()
    candidate = deepcopy(baseline)
    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "NO_BREAK_FOUND"
    assert report.next_evidence == []


def test_output_schema_change_is_not_asserted_as_runtime_break():
    baseline = snapshot(output_schema={"type": "object"})
    candidate = snapshot(server_version="1.1.0")
    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "INDETERMINATE"
    assert any(item.rule_id == "MRC-EVIDENCE-003" for item in report.findings)


def test_partial_catalog_does_not_hide_regression_in_common_observed_tool():
    baseline = snapshot()
    candidate = snapshot(
        server_version="1.1.0",
        complete=False,
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
            },
            "required": ["query", "limit"],
            "additionalProperties": False,
        },
    )
    consumer = profile(
        examples=[{"id": "known-query", "tool": "search", "input": {"query": "mcp"}}]
    )

    report = compare_snapshots(baseline, candidate, consumer)

    assert report.status == "BREAKING"
    assert report.comparable is True
    assert any(item.rule_id == "MRC-EVIDENCE-006" for item in report.findings)


def test_unknown_server_build_prevents_release_attribution():
    baseline = snapshot()
    candidate = snapshot(server_version="unknown")
    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "INDETERMINATE"
    assert "server_build_unknown" in report.blockers
    assert any(item.rule_id == "MRC-CONTEXT-004" for item in report.findings)


def test_invalid_protocol_revision_is_indeterminate_not_parse_failure():
    baseline = snapshot()
    candidate = snapshot(protocol="not-a-date")
    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "INDETERMINATE"
    assert "invalid_protocol_revision" in report.blockers
    assert any(item.rule_id == "MRC-CONTEXT-003" for item in report.findings)


def test_authorization_context_mismatch_with_input_regression_is_indeterminate():
    baseline = snapshot()
    candidate = snapshot(
        server_version="1.1.0",
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
            },
            "required": ["query", "limit"],
            "additionalProperties": False,
        },
    )
    candidate["context"]["authorization"] = {
        "profile_id": "admin-fixture",
        "fingerprint": "sha256:different-profile",
    }
    consumer = profile(
        examples=[{"id": "known-query", "tool": "search", "input": {"query": "mcp"}}]
    )

    report = compare_snapshots(baseline, candidate, consumer)

    assert report.status == "INDETERMINATE"
    assert report.comparable is False
    assert "authorization_context_mismatch" in report.blockers
    request = evidence_request(report, "authorization_context_mismatch")
    assert "access token" in request["action"]
    finding = next(item for item in report.findings if item.rule_id == "MRC-COMPAT-003")
    assert finding.level == "warning"
    assert finding.evidence["baseline_accepted"] is True
    assert finding.evidence["candidate_accepted"] is False


def test_server_capability_change_is_not_silently_ignored():
    baseline = snapshot()
    candidate = snapshot(server_version="1.1.0")
    candidate["context"]["server_capabilities"] = {
        "tools": {},
        "resources": {"subscribe": True},
    }
    report = compare_snapshots(baseline, candidate, profile())
    assert report.status == "INDETERMINATE"
    assert any(item.rule_id == "MRC-CHANGE-003" for item in report.findings)


def test_client_capability_context_mismatch_prevents_release_attribution():
    baseline = snapshot()
    candidate = snapshot(server_version="1.1.0")
    candidate["context"]["client"]["capabilities"] = {"sampling": {}}
    report = compare_snapshots(baseline, candidate, profile())
    assert report.status == "INDETERMINATE"
    assert "client_context_mismatch" in report.blockers


def test_required_tool_removal_with_mismatched_context_is_indeterminate():
    baseline = snapshot()
    candidate = snapshot(protocol="2025-11-25", server_version="1.1.0")
    candidate["tools"] = {}

    report = compare_snapshots(
        baseline,
        candidate,
        profile(required=["search"], complete=True),
    )

    assert report.status == "INDETERMINATE"
    assert "protocol_version_mismatch" in report.blockers
    assert any(item.rule_id == "MRC-EVIDENCE-008" for item in report.findings)
    assert not any(item.rule_id == "MRC-COMPAT-001" for item in report.findings)


def test_consumer_tool_absent_from_both_catalogs_is_indeterminate():
    baseline = snapshot()
    candidate = snapshot(server_version="1.1.0")

    report = compare_snapshots(
        baseline,
        candidate,
        profile(required=["admin_only_tool"], complete=True),
    )

    assert report.status == "INDETERMINATE"
    assert any(item.rule_id == "MRC-EVIDENCE-007" for item in report.findings)


def test_server_instructions_change_is_reported_as_out_of_scope():
    baseline = snapshot()
    candidate = snapshot(server_version="1.1.0")
    baseline["context"]["server_instructions"] = "Read records only."
    candidate["context"]["server_instructions"] = "Read and update records."

    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "INDETERMINATE"
    finding = next(item for item in report.findings if item.rule_id == "MRC-CHANGE-004")
    assert finding.level == "warning"
    assert finding.evidence["baseline_instructions_present"] is True
    assert finding.evidence["candidate_instructions_present"] is True


def test_tools_list_cache_metadata_change_is_indeterminate():
    baseline = snapshot()
    candidate = snapshot(server_version="1.1.0")
    baseline["context"]["capture"]["provenance"] = {
        "tools_list_response": {
            "result_type": "complete",
            "cache_scope": "public",
            "ttl_ms": 300000,
            "has_next_cursor": False,
        }
    }
    candidate["context"]["capture"]["provenance"] = {
        "tools_list_response": {
            "result_type": "complete",
            "cache_scope": "private",
            "ttl_ms": 0,
            "has_next_cursor": False,
        }
    }

    report = compare_snapshots(baseline, candidate, profile())

    assert report.status == "INDETERMINATE"
    finding = next(item for item in report.findings if item.rule_id == "MRC-CHANGE-005")
    assert finding.level == "warning"
    assert finding.evidence["baseline_response_metadata"]["cache_scope"] == "public"
    assert finding.evidence["candidate_response_metadata"]["cache_scope"] == "private"
    request = evidence_request(report, "cache_metadata_runtime_semantics")
    assert "cache expiry" in request["action"]
    assert "authorization partitions" in request["action"]


def test_incomplete_catalog_recommends_complete_pagination_evidence():
    baseline = snapshot()
    candidate = snapshot(complete=False)
    candidate["tools"] = {}

    report = compare_snapshots(
        baseline,
        candidate,
        profile(required=["search"], complete=True),
    )

    request = next(item for item in report.next_evidence if item["trigger"] == "catalog_incomplete")
    assert "nextCursor" in request["action"]
    assert report.status == "INDETERMINATE"


def test_changed_input_schema_without_examples_requests_consumer_inputs():
    baseline = snapshot()
    candidate = snapshot(
        server_version="1.1.0",
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
            },
            "required": ["query", "limit"],
            "additionalProperties": False,
        },
    )

    report = compare_snapshots(baseline, candidate, profile())

    request = evidence_request(report, "consumer_examples_missing")
    assert "consumer" in request["action"]
    assert report.status == "INDETERMINATE"


def test_output_schema_delta_requests_runtime_observation_without_claiming_one():
    baseline = snapshot(output_schema={"type": "object"})
    candidate = snapshot(
        server_version="1.1.0",
        output_schema={"type": "array", "items": {"type": "string"}},
    )

    report = compare_snapshots(baseline, candidate, profile())

    request = evidence_request(report, "runtime_output_unobserved")
    assert "separate runtime check" in request["action"]
    assert report.status == "INDETERMINATE"


def test_next_evidence_is_exposed_in_json_text_and_sarif():
    baseline = snapshot(protocol="2025-11-25")
    candidate = snapshot()
    report = compare_snapshots(baseline, candidate, profile())

    json_report = json.loads(render_json(report))
    sarif_report = json.loads(render_sarif(report))

    assert json_report["next_evidence"] == report.next_evidence
    assert sarif_report["runs"][0]["properties"]["nextEvidence"] == report.next_evidence
    assert "Next evidence to collect:" in render_text(report)
