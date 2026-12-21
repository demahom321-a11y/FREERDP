from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from mcp_release_check.context_fence import ContextBinding
from mcp_release_check.delivery import ContextBoundDeliveryDispatcher
from mcp_release_check.sqlite_fence import (
    ActiveDeliveryGateError,
    SQLiteContextEpochFence,
)



def binding(auth: str = "a", server: str = "b", catalog: str = "c") -> ContextBinding:
    return ContextBinding(
        authorization_context_fingerprint=auth * 64,
        server_identity_fingerprint=server * 64,
        protocol_revision="2026-07-28",
        tool_catalog_fingerprint=catalog * 64,
    )


def enqueue_one(fence: SQLiteContextEpochFence, *, operation_id: str = "op-1"):
    lease = fence.begin_operation(operation_id)
    verdict, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id=f"invoke-{operation_id}",
        payload_ref=f"secure-result://opaque/{operation_id}",
    )
    assert verdict.allowed and delivery_id is not None
    assert fence.finish_operation(lease)
    return delivery_id


def test_active_dispatch_gate_blocks_epoch_transition_until_writer_finishes(tmp_path: Path):
    database = tmp_path / "gate.sqlite3"
    fence = SQLiteContextEpochFence(database, binding(), dispatch_lease_seconds=1.0)
    delivery_id = enqueue_one(fence)
    intent = fence.claim_delivery("worker-a")
    assert intent is not None
    assert intent.delivery_id == delivery_id
    assert fence.begin_delivery(intent).allowed

    with pytest.raises(ActiveDeliveryGateError) as caught:
        fence.transition(binding(server="d"))

    assert caught.value.delivery_id == delivery_id
    assert fence.epoch == 1
    assert fence.dispatching_delivery_count == 1
    assert fence.finish_delivery(intent, outcome="sent")
    assert fence.delivery_status(delivery_id) == "sent"

    transition = fence.transition(binding(server="d"))
    assert transition.current_epoch == 2


def test_expired_dispatch_gate_becomes_unknown_before_context_transition(tmp_path: Path):
    fence = SQLiteContextEpochFence(
        tmp_path / "expired.sqlite3",
        binding(),
        dispatch_lease_seconds=0.02,
    )
    delivery_id = enqueue_one(fence)
    intent = fence.claim_delivery("worker-crashed")
    assert intent is not None
    assert fence.begin_delivery(intent).allowed
    time.sleep(0.04)

    transition = fence.transition(binding(auth="d"))

    assert transition.current_epoch == 2
    assert fence.delivery_status(delivery_id) == "unknown"
    assert fence.dispatching_delivery_count == 0
    assert fence.unknown_delivery_count == 1
    assert fence.claim_delivery("worker-recovery") is None
    assert fence.finish_delivery(intent, outcome="sent") is False


def test_dispatcher_holds_gate_during_send_and_renews_it(tmp_path: Path):
    async def scenario():
        database = tmp_path / "dispatcher.sqlite3"
        fence = SQLiteContextEpochFence(
            database,
            binding(),
            dispatch_lease_seconds=0.06,
        )
        delivery_id = enqueue_one(fence, operation_id="dispatcher-op")
        entered = asyncio.Event()
        release = asyncio.Event()
        sent: list[tuple[str, int, Any]] = []

        async def resolve(reference: str) -> str:
            return f"payload:{reference}"

        async def send(invocation_id: str, epoch: int, payload: Any) -> None:
            entered.set()
            await release.wait()
            sent.append((invocation_id, epoch, payload))

        dispatcher = ContextBoundDeliveryDispatcher(
            fence,
            resolve_payload=resolve,
            send=send,
            heartbeat_interval_seconds=0.01,
        )
        task = asyncio.create_task(dispatcher.deliver_next("delivery-worker"))
        await asyncio.wait_for(entered.wait(), timeout=2)

        other_worker = SQLiteContextEpochFence(
            database,
            binding(),
            dispatch_lease_seconds=0.06,
        )
        await asyncio.sleep(0.10)
        with pytest.raises(ActiveDeliveryGateError):
            other_worker.transition(binding(server="e"))

        release.set()
        outcome = await asyncio.wait_for(task, timeout=2)
        assert outcome.status == "sent"
        assert outcome.delivery_id == delivery_id
        assert sent == [
            (
                "invoke-dispatcher-op",
                1,
                "payload:secure-result://opaque/dispatcher-op",
            )
        ]
        assert fence.delivery_status(delivery_id) == "sent"
        assert other_worker.transition(binding(server="e")).current_epoch == 2

    asyncio.run(scenario())



def test_dispatcher_marks_sender_failure_unknown_and_never_replays(tmp_path: Path):
    async def scenario():
        fence = SQLiteContextEpochFence(tmp_path / "send-failure.sqlite3", binding())
        delivery_id = enqueue_one(fence, operation_id="send-failure")
        calls = 0

        def resolve(_reference: str) -> dict[str, str]:
            return {"result": "private"}

        async def fail_send(_invocation_id: str, _epoch: int, _payload: Any) -> None:
            nonlocal calls
            calls += 1
            raise TimeoutError("recipient acknowledgement was lost")

        dispatcher = ContextBoundDeliveryDispatcher(
            fence,
            resolve_payload=resolve,
            send=fail_send,
            heartbeat_interval_seconds=0.01,
        )
        outcome = await dispatcher.deliver_next("worker-a")

        assert outcome.status == "unknown"
        assert outcome.delivery_id == delivery_id
        assert outcome.reason == "send_failed:TimeoutError"
        assert calls == 1
        assert fence.delivery_status(delivery_id) == "unknown"
        assert fence.claim_delivery("worker-b") is None
        assert fence.transition(binding(server="d")).current_epoch == 2

    asyncio.run(scenario())



def test_context_switch_during_payload_resolution_discards_before_send(tmp_path: Path):
    async def scenario():
        database = tmp_path / "resolve-race.sqlite3"
        fence = SQLiteContextEpochFence(database, binding())
        delivery_id = enqueue_one(fence, operation_id="resolve-race")
        resolving = asyncio.Event()
        release = asyncio.Event()
        sent: list[str] = []

        async def resolve(_reference: str) -> str:
            resolving.set()
            await release.wait()
            return "payload"

        async def send(invocation_id: str, _epoch: int, _payload: Any) -> None:
            sent.append(invocation_id)

        dispatcher = ContextBoundDeliveryDispatcher(
            fence,
            resolve_payload=resolve,
            send=send,
        )
        task = asyncio.create_task(dispatcher.deliver_next("worker-a"))
        await asyncio.wait_for(resolving.wait(), timeout=2)
        fence.transition(binding(auth="d"))
        release.set()

        outcome = await asyncio.wait_for(task, timeout=2)
        assert outcome.status == "discarded"
        assert outcome.delivery_id == delivery_id
        assert sent == []
        assert fence.delivery_status(delivery_id) == "discarded"

    asyncio.run(scenario())



def test_dispatch_claim_cannot_be_replaced_by_a_different_fence_key(tmp_path: Path):
    database = tmp_path / "fence-keys.sqlite3"
    first = SQLiteContextEpochFence(database, binding(), fence_key="user-a")
    second = SQLiteContextEpochFence(database, binding(), fence_key="user-b")
    delivery_id = enqueue_one(first, operation_id="scoped")
    intent = first.claim_delivery("worker-a")
    assert intent is not None
    assert second.begin_delivery(intent).decision.value == "unknown_operation"
    assert first.delivery_status(delivery_id) == "claimed"
