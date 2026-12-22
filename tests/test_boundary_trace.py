from __future__ import annotations

import json
from dataclasses import replace

import pytest

from mcp_release_check.boundary_trace import (
    BoundaryContext,
    BoundaryDecision,
    BoundaryObservation,
    BoundaryRequest,
    BoundaryTrace,
    BoundaryTraceStatus,
    CacheMode,
    TraceStage,
)

DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


def trace(
    decisions: tuple[BoundaryDecision, BoundaryDecision, BoundaryDecision] = (
        BoundaryDecision.ALLOW,
        BoundaryDecision.ALLOW,
        BoundaryDecision.ALLOW,
    ),
) -> BoundaryTrace:
    return BoundaryTrace(
        trace_id="trace-01",
        context=BoundaryContext(
            authorization_context_fingerprint=DIGEST_A,
            server_identity_fingerprint=DIGEST_B,
            protocol_revision="2026-07-28",
            tool_catalog_fingerprint=DIGEST_A,
            tool_schema_fingerprint=DIGEST_B,
        ),
        request=BoundaryRequest(
            request_id="request-42",
            method="tools/call",
            transport="streamable_http",
            tool_name="read_report",
            request_fingerprint=DIGEST_A,
        ),
        observations=(
            BoundaryObservation(
                TraceStage.CACHE_GATEWAY, decisions[0], 1, cache_mode=CacheMode.MISS
            ),
            BoundaryObservation(TraceStage.SERVER_AUTHORIZATION, decisions[1], 2),
            BoundaryObservation(TraceStage.RECIPIENT, decisions[2], 3),
        ),
    )


def test_complete_allow_trace_is_delivered_and_round_trips_deterministically() -> None:
    original = trace()

    encoded = original.to_json()
    restored = BoundaryTrace.from_json(encoded)

    assert original.status is BoundaryTraceStatus.DELIVERED
    assert restored == original
    assert restored.to_json() == encoded
    assert restored.sha256 == original.sha256


@pytest.mark.parametrize("stage_index", [0, 1, 2])
def test_any_explicit_deny_is_decisive(stage_index: int) -> None:
    decisions = [
        BoundaryDecision.ALLOW,
        BoundaryDecision.ALLOW,
        BoundaryDecision.ALLOW,
    ]
    decisions[stage_index] = BoundaryDecision.DENY

    assert trace(tuple(decisions)).status is BoundaryTraceStatus.DENIED


@pytest.mark.parametrize("stage_index", [0, 1, 2])
def test_unknown_at_any_boundary_is_indeterminate(stage_index: int) -> None:
    decisions = [
        BoundaryDecision.ALLOW,
        BoundaryDecision.ALLOW,
        BoundaryDecision.ALLOW,
    ]
    decisions[stage_index] = BoundaryDecision.UNKNOWN

    assert trace(tuple(decisions)).status is BoundaryTraceStatus.INDETERMINATE


def test_missing_observation_is_indeterminate_not_success() -> None:
    complete = trace()
    partial = replace(complete, observations=complete.observations[:2])

    assert partial.status is BoundaryTraceStatus.INDETERMINATE


def test_trace_document_contains_only_allowlisted_metadata_and_fingerprints() -> None:
    payload = trace().to_dict()
    encoded = trace().to_json()

    assert "authorization" not in payload["request"]
    assert "params" not in payload["request"]
    assert "result" not in payload
    assert "token" not in encoded
    assert "raw_claims" not in encoded


def test_duplicate_stages_are_rejected() -> None:
    complete = trace()
    with pytest.raises(ValueError, match="at most once"):
        replace(
            complete,
            observations=(complete.observations[0], complete.observations[0]),
        )


def test_observations_must_follow_boundary_order() -> None:
    complete = trace()
    with pytest.raises(ValueError, match="order"):
        replace(
            complete,
            observations=(complete.observations[1], complete.observations[0]),
        )


def test_observation_sequences_must_be_strictly_increasing() -> None:
    complete = trace()
    with pytest.raises(ValueError, match="strictly increasing"):
        replace(
            complete,
            observations=(
                complete.observations[0],
                replace(complete.observations[1], sequence=1),
                complete.observations[2],
            ),
        )


def test_cache_mode_is_not_accepted_for_other_stages() -> None:
    with pytest.raises(ValueError, match="only valid"):
        BoundaryObservation(
            TraceStage.RECIPIENT,
            BoundaryDecision.ALLOW,
            1,
            cache_mode=CacheMode.HIT,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("authorization_context_fingerprint", "not-a-digest"),
        ("server_identity_fingerprint", "G" * 64),
        ("tool_catalog_fingerprint", "f" * 63),
    ],
)
def test_context_fingerprints_must_be_sha256_hex(field: str, value: str) -> None:
    context = BoundaryContext(
        authorization_context_fingerprint=DIGEST_A,
        server_identity_fingerprint=DIGEST_B,
        protocol_revision="2026-07-28",
        tool_catalog_fingerprint=DIGEST_A,
    )
    with pytest.raises(ValueError, match="SHA-256"):
        replace(context, **{field: value})


def test_request_parameters_and_raw_claims_are_rejected_by_schema() -> None:
    payload = trace().to_dict()
    payload["request"]["params"] = {"customer_id": "private"}
    with pytest.raises(ValueError, match="unknown"):
        BoundaryTrace.from_json(json.dumps(payload))


def test_duplicate_json_keys_are_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate JSON key"):
        BoundaryTrace.from_json('{"format":"first","format":"second"}')


def test_serialized_status_is_recomputed_not_trusted() -> None:
    payload = trace().to_dict()
    payload["status"] = BoundaryTraceStatus.DENIED.value
    with pytest.raises(ValueError, match="does not match"):
        BoundaryTrace.from_json(json.dumps(payload))


def test_trace_identifier_and_reason_codes_are_bounded_machine_values() -> None:
    with pytest.raises(ValueError, match="safe identifier"):
        replace(trace(), trace_id="contains spaces")
    with pytest.raises(ValueError, match="machine-readable"):
        BoundaryObservation(
            TraceStage.CACHE_GATEWAY,
            BoundaryDecision.DENY,
            1,
            reason_code="Free text with secrets",
        )
