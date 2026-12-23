import threading

import pytest

from mcp_release_check.context_fence import (
    ContextBinding,
    ContextEpochFence,
    FenceDecision,
)


def binding(
    *,
    authorization: str = "a",
    server: str = "b",
    protocol: str = "2026-07-28",
    catalog: str = "c",
) -> ContextBinding:
    return ContextBinding(
        authorization_context_fingerprint=authorization * 64,
        server_identity_fingerprint=server * 64,
        protocol_revision=protocol,
        tool_catalog_fingerprint=catalog * 64,
    )


def test_operation_is_allowed_when_context_is_unchanged_at_both_release_boundaries():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("read-profile")

    cache = fence.authorize_release(lease, boundary="cache_write")
    delivery = fence.authorize_release(lease, boundary="result_delivery")

    assert cache.decision is FenceDecision.ALLOW
    assert delivery.decision is FenceDecision.ALLOW
    assert cache.captured_epoch == cache.current_epoch == 1
    assert fence.finish_operation(lease) is True
    assert fence.pending_count == 0


@pytest.mark.parametrize(
    ("field", "replacement", "dimension"),
    [
        ("authorization", "b", "authorization_context"),
        ("server", "d", "server_identity"),
        ("protocol", "2025-11-25", "protocol_revision"),
        ("catalog", "d", "tool_catalog"),
    ],
)
def test_any_binding_change_fences_in_flight_operations(field, replacement, dimension):
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("pending-call")
    updated = binding(**{field: replacement})

    transition = fence.transition(updated)
    cache = fence.authorize_release(lease, boundary="cache_write")
    delivery = fence.authorize_release(lease, boundary="result_delivery")

    assert transition.changed is True
    assert transition.previous_epoch == 1
    assert transition.current_epoch == 2
    assert transition.changed_dimensions == (dimension,)
    assert cache.decision is FenceDecision.DROP_STALE
    assert delivery.decision is FenceDecision.DROP_STALE
    assert cache.stale_reasons == (dimension, "epoch_advanced")
    assert fence.finish_operation(lease) is True


def test_identical_binding_does_not_advance_the_epoch():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("same-context")

    transition = fence.transition(binding())

    assert transition.changed is False
    assert transition.previous_epoch == transition.current_epoch == 1
    assert fence.authorize_release(lease, boundary="result_delivery").allowed


def test_aba_transition_never_revives_an_old_operation_lease():
    original = binding()
    fence = ContextEpochFence(original)
    lease = fence.begin_operation("in-flight")

    fence.transition(binding(authorization="b"))
    transition_back = fence.transition(original)

    verdict = fence.authorize_release(lease, boundary="result_delivery")

    assert transition_back.current_epoch == 3
    assert transition_back.changed is True
    assert verdict.decision is FenceDecision.DROP_STALE
    assert verdict.stale_reasons == ("epoch_advanced",)


def test_new_operation_uses_the_new_epoch_after_transition():
    fence = ContextEpochFence(binding())
    old_lease = fence.begin_operation("old")
    fence.transition(binding(authorization="b"))
    new_lease = fence.begin_operation("new")

    assert new_lease.epoch == 2
    assert (
        fence.authorize_release(old_lease, boundary="result_delivery").decision
        is FenceDecision.DROP_STALE
    )
    assert (
        fence.authorize_release(new_lease, boundary="result_delivery").decision
        is FenceDecision.ALLOW
    )


def test_unknown_or_finished_lease_fails_closed():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("first")
    assert fence.finish_operation(lease) is True

    verdict = fence.authorize_release(lease, boundary="cache_write")

    assert verdict.decision is FenceDecision.UNKNOWN_OPERATION
    assert verdict.allowed is False


def test_lease_from_another_fence_is_not_accepted():
    first = ContextEpochFence(binding())
    second = ContextEpochFence(binding())
    lease = first.begin_operation("cross-fence")

    verdict = second.authorize_release(lease, boundary="result_delivery")

    assert verdict.decision is FenceDecision.UNKNOWN_OPERATION


def test_duplicate_pending_operation_ids_are_rejected():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("same-id")

    with pytest.raises(ValueError, match="already pending"):
        fence.begin_operation("same-id")

    assert fence.finish_operation(lease) is True
    assert fence.begin_operation("same-id").operation_id == "same-id"


def test_invalid_fingerprint_is_rejected_without_storing_raw_context():
    with pytest.raises(ValueError, match="fingerprint"):
        ContextBinding(
            authorization_context_fingerprint="Bearer secret-token",
            server_identity_fingerprint="b" * 64,
            protocol_revision="2026-07-28",
            tool_catalog_fingerprint="c" * 64,
        )


def test_empty_protocol_revision_is_rejected():
    with pytest.raises(ValueError, match="protocol_revision"):
        ContextBinding(
            authorization_context_fingerprint="a" * 64,
            server_identity_fingerprint="b" * 64,
            protocol_revision=" ",
            tool_catalog_fingerprint="c" * 64,
        )


def test_stale_lease_never_runs_the_cache_or_delivery_callback():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("stale")
    fence.transition(binding(authorization="b"))
    commits = []

    for boundary in ("request_dispatch", "cache_write", "result_delivery"):
        verdict, result = fence.commit_if_current(
            lease,
            boundary=boundary,
            commit=lambda boundary=boundary: commits.append(boundary),
        )
        assert verdict.decision is FenceDecision.DROP_STALE
        assert result is None

    assert commits == []


def test_commit_callback_is_linearized_before_a_concurrent_context_transition():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("linearized")
    callback_entered = threading.Event()
    release_callback = threading.Event()
    transition_started = threading.Event()
    transition_finished = threading.Event()
    committed = []

    def commit():
        callback_entered.set()
        assert release_callback.wait(timeout=3)
        committed.append("delivered")
        return "ok"

    def transition():
        transition_started.set()
        fence.transition(binding(server="d"))
        transition_finished.set()

    result_holder = []
    commit_thread = threading.Thread(
        target=lambda: result_holder.append(
            fence.commit_if_current(lease, boundary="request_dispatch", commit=commit)
        )
    )
    commit_thread.start()
    assert callback_entered.wait(timeout=3)

    transition_thread = threading.Thread(target=transition)
    transition_thread.start()
    assert transition_started.wait(timeout=3)
    assert transition_finished.is_set() is False

    release_callback.set()
    commit_thread.join(timeout=3)
    transition_thread.join(timeout=3)

    assert not commit_thread.is_alive()
    assert not transition_thread.is_alive()
    verdict, result = result_holder[0]
    assert verdict.decision is FenceDecision.ALLOW
    assert result == "ok"
    assert committed == ["delivered"]
    assert transition_finished.is_set()
    assert (
        fence.authorize_release(lease, boundary="result_delivery").decision
        is FenceDecision.DROP_STALE
    )


def test_commit_callback_must_be_synchronous():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("async-callback")

    async def commit():
        return "not allowed"

    with pytest.raises(TypeError, match="synchronous and local"):
        fence.commit_if_current(lease, boundary="cache_write", commit=commit)


def test_invalid_release_boundary_is_rejected():
    fence = ContextEpochFence(binding())
    lease = fence.begin_operation("boundary")

    with pytest.raises(ValueError, match="unsupported release boundary"):
        fence.authorize_release(lease, boundary="send_token")


def test_commit_callback_cannot_reenter_a_context_transition() -> None:
    original = binding()
    fence = ContextEpochFence(original)
    lease = fence.begin_operation("reentrant-transition")

    def commit() -> str:
        nested_verdict, nested_result = fence.commit_if_current(
            lease,
            boundary="cache_write",
            commit=lambda: "nested",
        )
        assert nested_verdict.allowed
        assert nested_result == "nested"
        with pytest.raises(RuntimeError, match="must not re-enter"):
            fence.transition(binding(authorization="b"))
        return "committed"

    verdict, result = fence.commit_if_current(
        lease,
        boundary="cache_write",
        commit=commit,
    )

    assert verdict.decision is FenceDecision.ALLOW
    assert result == "committed"
    assert fence.epoch == 1
    assert fence.binding == original
    final_verdict = fence.authorize_release(lease, boundary="cache_write")
    assert final_verdict.allowed
