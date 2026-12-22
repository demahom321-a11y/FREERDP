from __future__ import annotations

import json

from experiments.false_public_lab import (
    CacheObservation,
    SharedCacheSimulator,
    build_observation,
    evaluate_public_variance,
    fingerprint,
)

import pytest

KEY = b"phase0-local-test-key-material-32-bytes-minimum"


def observe(principal: str, response: object, *, scope: str = "public", **kwargs):
    return build_observation(
        key=KEY,
        server_identity="https://synthetic.example/mcp",
        protocol_revision="2026-07-28",
        method="resources/read",
        request_params={"uri": "tenant://workspace/profile"},
        verified_principal=principal,
        comparison_round="round-1",
        cache_scope=scope,
        ttl_ms=30_000,
        response=response,
        **kwargs,
    )


def test_fingerprint_is_deterministic_domain_separated_and_keyed():
    one = fingerprint(KEY, domain="response", value={"a": 1, "b": 2})
    reordered = fingerprint(KEY, domain="response", value={"b": 2, "a": 1})
    other_domain = fingerprint(KEY, domain="principal", value={"a": 1, "b": 2})
    other_key = fingerprint(
        b"different-key-material-32-bytes-long!!",
        domain="response",
        value={"a": 1, "b": 2},
    )

    assert one == reordered
    assert one != other_domain
    assert one != other_key


def test_public_scope_with_principal_dependent_data_is_detected():
    observations = [
        observe("tenant-a", {"tenant": "A", "records": ["A-1"]}),
        observe("tenant-b", {"tenant": "B", "records": ["B-1"]}),
    ]

    report = evaluate_public_variance(observations)

    assert report["status"] == "PUBLIC_VARIANCE_DETECTED"
    assert report["summary"]["cross_principal_groups"] == 1
    assert report["findings"][0]["rule_id"] == "MCP-CACHE-PUBLIC-001"
    serialized = json.dumps(report)
    assert "tenant-a" not in serialized
    assert "tenant-b" not in serialized
    assert '"records"' not in serialized
    assert '"A-1"' not in serialized


def test_public_scope_with_identical_responses_has_a_narrow_no_variance_result():
    observations = [
        observe("tenant-a", {"catalog": ["search", "lookup"]}),
        observe("tenant-b", {"catalog": ["search", "lookup"]}),
    ]

    report = evaluate_public_variance(observations)

    assert report["status"] == "NO_PUBLIC_VARIANCE_OBSERVED"
    assert report["findings"] == []
    assert any("do not prove universal" in text for text in report["limitations"])


def test_private_scope_may_vary_between_principals_without_false_public_finding():
    observations = [
        observe("tenant-a", {"profile": "A"}, scope="private"),
        observe("tenant-b", {"profile": "B"}, scope="private"),
    ]

    report = evaluate_public_variance(observations)

    assert report["status"] == "NO_PUBLIC_VARIANCE_OBSERVED"
    assert report["findings"] == []


def test_single_principal_is_indeterminate_not_green():
    report = evaluate_public_variance([observe("tenant-a", {"profile": "A"})])

    assert report["status"] == "INDETERMINATE"


def test_separate_comparison_rounds_are_not_collapsed_into_one_observation_group():
    first = observe("tenant-a", {"version": 1})
    second = build_observation(
        key=KEY,
        server_identity="https://synthetic.example/mcp",
        protocol_revision="2026-07-28",
        method="resources/read",
        request_params={"uri": "tenant://workspace/profile"},
        verified_principal="tenant-b",
        comparison_round="round-2",
        cache_scope="public",
        ttl_ms=30_000,
        response={"version": 2},
    )

    report = evaluate_public_variance([first, second])

    assert report["status"] == "INDETERMINATE"
    assert report["findings"] == []


def test_different_requests_are_not_compared_as_public_variance():
    first = observe("tenant-a", {"value": "A"})
    second = build_observation(
        key=KEY,
        server_identity="https://synthetic.example/mcp",
        protocol_revision="2026-07-28",
        method="resources/read",
        request_params={"uri": "tenant://workspace/other"},
        verified_principal="tenant-b",
        comparison_round="round-1",
        cache_scope="public",
        ttl_ms=30_000,
        response={"value": "B"},
    )

    report = evaluate_public_variance([first, second])

    assert report["status"] == "INDETERMINATE"
    assert report["findings"] == []


def test_different_server_identities_are_not_compared():
    first = observe("tenant-a", {"value": "A"})
    second = build_observation(
        key=KEY,
        server_identity="https://different.example/mcp",
        protocol_revision="2026-07-28",
        method="resources/read",
        request_params={"uri": "tenant://workspace/profile"},
        verified_principal="tenant-b",
        comparison_round="round-1",
        cache_scope="public",
        ttl_ms=30_000,
        response={"value": "B"},
    )

    report = evaluate_public_variance([first, second])

    assert report["status"] == "INDETERMINATE"


def test_public_mislabelled_response_can_cross_principal_in_shared_cache_simulation():
    first = observe("tenant-a", {"tenant": "A"})
    second = observe("tenant-b", {"tenant": "B"})
    cache = SharedCacheSimulator()

    cache.put(
        server_fingerprint=first.server_fingerprint,
        method=first.method,
        request_fingerprint=first.request_fingerprint,
        principal_fingerprint=first.principal_fingerprint,
        cache_scope="public",
        value={"tenant": "A"},
    )
    served_to_b = cache.get(
        server_fingerprint=second.server_fingerprint,
        method=second.method,
        request_fingerprint=second.request_fingerprint,
        principal_fingerprint=second.principal_fingerprint,
        cache_scope="public",
    )

    assert served_to_b is not None
    owner, value = served_to_b
    assert owner == first.principal_fingerprint
    assert value == {"tenant": "A"}
    assert value != {"tenant": "B"}


def test_private_scope_partitions_shared_cache():
    first = observe("tenant-a", {"tenant": "A"}, scope="private")
    second = observe("tenant-b", {"tenant": "B"}, scope="private")
    cache = SharedCacheSimulator()

    cache.put(
        server_fingerprint=first.server_fingerprint,
        method=first.method,
        request_fingerprint=first.request_fingerprint,
        principal_fingerprint=first.principal_fingerprint,
        cache_scope="private",
        value={"tenant": "A"},
    )
    result_for_b = cache.get(
        server_fingerprint=second.server_fingerprint,
        method=second.method,
        request_fingerprint=second.request_fingerprint,
        principal_fingerprint=second.principal_fingerprint,
        cache_scope="private",
    )

    assert result_for_b is None


def test_same_request_disagreeing_on_cache_scope_is_flagged_for_review():
    first = observe("tenant-a", {"value": "A"}, scope="public")
    second = observe("tenant-b", {"value": "B"}, scope="private")

    report = evaluate_public_variance([first, second])

    assert report["status"] == "SCOPE_INCONSISTENCY_DETECTED"
    assert report["findings"][0]["rule_id"] == "MCP-CACHE-SCOPE-001"
    assert "review" in report["findings"][0]["message"]


def test_paginated_pages_must_keep_one_scope_for_the_same_chain():
    first = observe(
        "tenant-a",
        {"items": ["first"]},
        scope="private",
        page_chain="list-run-1",
        page_index=0,
        cursor=None,
    )
    second = observe(
        "tenant-a",
        {"items": ["second"]},
        scope="public",
        page_chain="list-run-1",
        page_index=1,
        cursor="cursor-1",
    )

    report = evaluate_public_variance([first, second])

    assert report["status"] == "SCOPE_INCONSISTENCY_DETECTED"
    assert report["findings"][0]["rule_id"] == "MCP-CACHE-PAGE-001"


def test_page_chain_identity_is_bound_to_principal_and_request():
    first = observe(
        "tenant-a",
        {"items": ["first"]},
        scope="private",
        page_chain="reused-id",
        page_index=0,
    )
    second = observe(
        "tenant-b",
        {"items": ["second"]},
        scope="public",
        page_chain="reused-id",
        page_index=1,
        cursor="cursor-1",
    )

    report = evaluate_public_variance([first, second])

    assert report["status"] == "INDETERMINATE"
    assert report["findings"] == []


def test_observations_reject_non_cacheable_method_and_invalid_scope():
    with pytest.raises(ValueError, match="not cacheable"):
        build_observation(
            key=KEY,
            server_identity="server",
            protocol_revision="2026-07-28",
            method="tools/call",
            request_params={},
            verified_principal="tenant-a",
            comparison_round="round-1",
            cache_scope="public",
            ttl_ms=1,
            response={},
        )


def test_invalid_fingerprint_and_negative_ttl_are_rejected():
    with pytest.raises(ValueError, match="fingerprint"):
        CacheObservation(
            server_fingerprint="not-a-fingerprint",
            protocol_revision="2026-07-28",
            method="tools/list",
            request_fingerprint="a" * 64,
            comparison_round_fingerprint="d" * 64,
            principal_fingerprint="b" * 64,
            cache_scope="public",
            ttl_ms=0,
            response_fingerprint="c" * 64,
        )
    with pytest.raises(ValueError, match="ttl_ms"):
        build_observation(
            key=KEY,
            server_identity="server",
            protocol_revision="2026-07-28",
            method="tools/list",
            request_params={},
            verified_principal="tenant-a",
            comparison_round="round-1",
            cache_scope="public",
            ttl_ms=-1,
            response={},
        )
