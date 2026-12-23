from __future__ import annotations

import multiprocessing
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from mcp_release_check.context_fence import FenceDecision
from mcp_release_check.sqlite_fence import (
    ActiveDeliveryGateError,
    SQLiteContextEpochFence,
)


def binding(
    *,
    authorization: str = "a",
    server: str = "b",
    protocol: str = "2026-07-28",
    catalog: str = "c",
):
    from mcp_release_check.context_fence import ContextBinding

    def fingerprint(value: str) -> str:
        return value if len(value) == 64 else value * 64

    return ContextBinding(
        authorization_context_fingerprint=fingerprint(authorization),
        server_identity_fingerprint=fingerprint(server),
        protocol_revision=protocol,
        tool_catalog_fingerprint=fingerprint(catalog),
    )


def _race_same_operation(database: str, barrier, result_queue) -> None:
    fence = SQLiteContextEpochFence(database, binding())
    barrier.wait(timeout=10)
    try:
        lease = fence.begin_operation("race-operation")
        result_queue.put(("won", lease.lease_id))
    except ValueError:
        result_queue.put(("blocked", None))


def _transition_many(database: str, worker: int, count: int, result_queue) -> None:
    try:
        fence = SQLiteContextEpochFence(database, binding())
        for item in range(count):
            marker = f"{worker * count + item + 10:064x}"
            updated = binding(
                authorization=marker,
                server=f"{worker + 20:064x}",
                protocol=f"revision-{worker}-{item}",
                catalog=f"{worker * count + item + 30:064x}",
            )
            fence.transition(updated)
    except BaseException as exc:
        result_queue.put(("error", repr(exc)))
        raise
    else:
        result_queue.put(("done", worker))


def test_sqlite_fence_persists_binding_and_epoch_across_instances(tmp_path: Path):
    database = tmp_path / "fence.sqlite3"
    first = SQLiteContextEpochFence(database, binding(), fence_key="user-session")
    lease = first.begin_operation("pending")

    transition = first.transition(binding(authorization="d"))
    restarted = SQLiteContextEpochFence(database, binding(), fence_key="user-session")

    assert transition.current_epoch == 2
    assert restarted.epoch == 2
    assert restarted.binding == binding(authorization="d")
    assert (
        restarted.authorize_release(lease, boundary="result_delivery").decision
        is FenceDecision.DROP_STALE
    )
    assert restarted.finish_operation(lease) is True


def test_two_processes_cannot_create_the_same_pending_operation_id(tmp_path: Path):
    database = str(tmp_path / "fence.sqlite3")
    SQLiteContextEpochFence(database, binding())
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    result_queue = context.Queue()
    workers = [
        context.Process(target=_race_same_operation, args=(database, barrier, result_queue))
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    results = [result_queue.get(timeout=20) for _ in workers]
    for worker in workers:
        worker.join(timeout=20)
        assert worker.exitcode == 0

    assert sorted(result[0] for result in results) == ["blocked", "won"]


def test_concurrent_process_transitions_advance_one_monotonic_epoch(tmp_path: Path):
    database = str(tmp_path / "fence.sqlite3")
    SQLiteContextEpochFence(database, binding())
    context = multiprocessing.get_context("spawn")
    result_queue = context.Queue()
    workers = [
        context.Process(target=_transition_many, args=(database, number, 12, result_queue))
        for number in (0, 1)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    assert sorted(result_queue.get(timeout=5) for _ in workers) == [("done", 0), ("done", 1)]

    observed = SQLiteContextEpochFence(database, binding())
    assert observed.epoch == 25


def test_sqlite_commit_and_transition_are_linearized_across_instances(tmp_path: Path):
    database = tmp_path / "fence.sqlite3"
    first = SQLiteContextEpochFence(database, binding())
    second = SQLiteContextEpochFence(database, binding())
    lease = first.begin_operation("linearized")
    callback_entered = threading.Event()
    release_callback = threading.Event()
    transition_started = threading.Event()
    transition_finished = threading.Event()
    committed: list[str] = []
    commit_result = []

    def commit():
        callback_entered.set()
        assert release_callback.wait(timeout=5)
        committed.append("queued")
        return "ok"

    def run_commit():
        commit_result.append(
            first.commit_if_current(lease, boundary="request_dispatch", commit=commit)
        )

    def run_transition():
        transition_started.set()
        second.transition(binding(server="e"))
        transition_finished.set()

    commit_thread = threading.Thread(target=run_commit)
    commit_thread.start()
    assert callback_entered.wait(timeout=5)

    transition_thread = threading.Thread(target=run_transition)
    transition_thread.start()
    assert transition_started.wait(timeout=5)
    time.sleep(0.05)
    assert not transition_finished.is_set()

    release_callback.set()
    commit_thread.join(timeout=5)
    transition_thread.join(timeout=5)
    assert not commit_thread.is_alive()
    assert not transition_thread.is_alive()

    verdict, result = commit_result[0]
    assert verdict.decision is FenceDecision.ALLOW
    assert result == "ok"
    assert committed == ["queued"]
    assert transition_finished.is_set()
    assert (
        second.authorize_release(lease, boundary="result_delivery").decision
        is FenceDecision.DROP_STALE
    )


def test_sqlite_stale_lease_never_executes_commit_callback(tmp_path: Path):
    fence = SQLiteContextEpochFence(tmp_path / "fence.sqlite3", binding())
    lease = fence.begin_operation("stale")
    fence.transition(binding(authorization="e"))
    called = []

    verdict, result = fence.commit_if_current(
        lease,
        boundary="cache_write",
        commit=lambda: called.append("should-not-run"),
    )

    assert verdict.decision is FenceDecision.DROP_STALE
    assert result is None
    assert called == []


def test_delivery_intent_is_discarded_when_context_changes_after_enqueue(tmp_path: Path):
    fence = SQLiteContextEpochFence(tmp_path / "fence.sqlite3", binding())
    lease = fence.begin_operation("operation-1")
    verdict, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id="invocation-1",
        payload_ref="secure-result://opaque/7db03f",
    )
    assert verdict.allowed
    assert delivery_id is not None
    assert fence.finish_operation(lease)

    intent = fence.claim_delivery("worker-a")
    assert intent is not None
    assert intent.delivery_id == delivery_id

    fence.transition(binding(authorization="f"))
    dispatch = fence.begin_delivery(intent)

    assert dispatch.decision is FenceDecision.DROP_STALE
    assert fence.delivery_status(delivery_id) == "discarded"
    assert fence.pending_delivery_count == 0


def test_current_delivery_has_an_atomic_dispatch_decision(tmp_path: Path):
    fence = SQLiteContextEpochFence(tmp_path / "fence.sqlite3", binding())
    lease = fence.begin_operation("operation-2")
    verdict, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id="invocation-2",
        payload_ref="secure-result://opaque/c2ac",
    )
    assert verdict.allowed
    assert delivery_id is not None
    assert fence.finish_operation(lease)

    intent = fence.claim_delivery("worker-b")
    assert intent is not None
    dispatch = fence.begin_delivery(intent)
    assert dispatch.decision is FenceDecision.ALLOW

    # A context switch waits until the delivery has settled.
    with pytest.raises(ActiveDeliveryGateError):
        fence.transition(binding(server="f"))
    assert fence.finish_delivery(intent, outcome="sent")
    assert fence.transition(binding(server="f")).current_epoch == 2
    assert fence.delivery_status(delivery_id) == "sent"


def test_expired_pre_dispatch_claim_can_be_reclaimed_but_old_claim_cannot_dispatch(tmp_path: Path):
    fence = SQLiteContextEpochFence(tmp_path / "fence.sqlite3", binding(), claim_ttl_seconds=0.01)
    lease = fence.begin_operation("operation-3")
    _, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id="invocation-3",
        payload_ref="secure-result://opaque/claim",
    )
    assert delivery_id is not None
    assert fence.finish_operation(lease)

    first = fence.claim_delivery("worker-old")
    assert first is not None
    time.sleep(0.03)
    recovery_worker = SQLiteContextEpochFence(
        tmp_path / "fence.sqlite3", binding(), claim_ttl_seconds=1.0
    )
    second = recovery_worker.claim_delivery("worker-new")
    assert second is not None
    assert second.claim_token != first.claim_token

    assert fence.begin_delivery(first).decision is FenceDecision.UNKNOWN_OPERATION
    assert recovery_worker.begin_delivery(second).decision is FenceDecision.ALLOW
    assert recovery_worker.finish_delivery(second, outcome="unknown")
    assert recovery_worker.delivery_status(delivery_id) == "unknown"


def test_delivery_queue_rejects_duplicate_invocation_and_stores_only_reference(tmp_path: Path):
    database = tmp_path / "fence.sqlite3"
    fence = SQLiteContextEpochFence(database, binding())
    lease = fence.begin_operation("operation-4")
    payload_ref = "secure-result://opaque/only-reference"
    _, delivery_id = fence.enqueue_delivery(
        lease, invocation_id="same-invocation", payload_ref=payload_ref
    )
    assert delivery_id is not None

    with pytest.raises(ValueError, match="already queued"):
        fence.enqueue_delivery(
            lease, invocation_id="same-invocation", payload_ref="secure-result://second"
        )

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT payload_ref FROM mcp_fence_deliveries WHERE delivery_id = ?",
            (delivery_id,),
        ).fetchone()
    assert row == (payload_ref,)


def test_fence_keys_are_isolated_in_one_database(tmp_path: Path):
    database = tmp_path / "fence.sqlite3"
    first = SQLiteContextEpochFence(database, binding(), fence_key="tenant-a")
    second = SQLiteContextEpochFence(database, binding(), fence_key="tenant-b")
    first.transition(binding(authorization="d"))

    assert first.epoch == 2
    assert second.epoch == 1
    assert second.binding == binding()


def test_database_schema_from_a_newer_version_is_rejected(tmp_path: Path):
    database = tmp_path / "future.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA user_version = 999")

    with pytest.raises(RuntimeError, match="newer than supported"):
        SQLiteContextEpochFence(database, binding())


def test_persistent_backend_rejects_in_memory_database():
    with pytest.raises(ValueError, match="persistent file"):
        SQLiteContextEpochFence(":memory:", binding())


def test_stuck_dispatch_is_reconciled_as_unknown_never_requeued(tmp_path: Path):
    fence = SQLiteContextEpochFence(tmp_path / "fence.sqlite3", binding())
    lease = fence.begin_operation("operation-stuck-dispatch")
    _, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id="invocation-stuck-dispatch",
        payload_ref="secure-result://opaque/stuck",
    )
    assert delivery_id is not None
    assert fence.finish_operation(lease)

    intent = fence.claim_delivery("worker-crashed")
    assert intent is not None
    assert fence.begin_delivery(intent).allowed
    assert fence.dispatching_delivery_count == 1

    time.sleep(0.03)
    assert fence.reconcile_stuck_dispatches(older_than_seconds=0.01) == 1
    assert fence.delivery_status(delivery_id) == "unknown"
    assert fence.unknown_delivery_count == 1
    assert fence.dispatching_delivery_count == 0
    assert fence.claim_delivery("worker-recovery") is None
    assert fence.finish_delivery(intent, outcome="sent") is False


@pytest.mark.parametrize("age", [0, -1, float("nan"), float("inf"), True])
def test_stuck_dispatch_reconciliation_rejects_invalid_age(tmp_path: Path, age):
    fence = SQLiteContextEpochFence(tmp_path / "fence.sqlite3", binding())
    with pytest.raises(ValueError, match="positive finite"):
        fence.reconcile_stuck_dispatches(older_than_seconds=age)
