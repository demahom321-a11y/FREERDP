from __future__ import annotations

import asyncio
from typing import Any

import httpx2
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mcp_release_check.context_fence import ContextBinding
from mcp_release_check.delivery import ContextBoundDeliveryDispatcher
from mcp_release_check.recipient_mailbox import (
    InvocationEpochMailbox,
    RecipientDeliveryNotSent,
    RecipientResultRejected,
)
from mcp_release_check.sqlite_fence import ActiveDeliveryGateError, SQLiteContextEpochFence


@pytest.fixture
def anyio_backend():
    return "asyncio"


def binding(auth: str = "a") -> ContextBinding:
    return ContextBinding(
        authorization_context_fingerprint=auth * 64,
        server_identity_fingerprint="b" * 64,
        protocol_revision="2026-07-28",
        tool_catalog_fingerprint="c" * 64,
    )


def enqueue(fence: SQLiteContextEpochFence, invocation_id: str) -> str:
    lease = fence.begin_operation(f"operation:{invocation_id}")
    verdict, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id=invocation_id,
        payload_ref=f"secure-result://{invocation_id}",
    )
    assert verdict.allowed and delivery_id is not None
    assert fence.finish_operation(lease)
    return delivery_id


class TrustedInvocationContextMiddleware:
    """Test-only stand-in for auth middleware that derives request scope."""

    def __init__(self, app: Any, *, contexts: dict[bytes, tuple[str, int]]) -> None:
        self.app = app
        self.contexts = contexts

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            authorization = dict(scope.get("headers", ())).get(b"authorization")
            context = self.contexts.get(authorization)
            if context is None:
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
            state = scope.setdefault("state", {})
            state["mcp_invocation_id"], state["mcp_epoch"] = context
        await self.app(scope, receive, send)


@pytest.mark.anyio
async def test_starlette_request_scope_is_the_final_recipient_boundary(tmp_path):
    fence = SQLiteContextEpochFence(tmp_path / "recipient.sqlite3", binding())
    invocation_id = "invoke-starlette-1"
    delivery_id = enqueue(fence, invocation_id)
    mailboxes: dict[str, InvocationEpochMailbox] = {}
    mailbox_ready = asyncio.Event()

    async def result_endpoint(request: Request) -> JSONResponse:
        request_invocation = request.state.mcp_invocation_id
        request_epoch = request.state.mcp_epoch
        mailbox = InvocationEpochMailbox(
            fence,
            invocation_id=request_invocation,
            epoch=request_epoch,
        )
        mailboxes[request_invocation] = mailbox
        mailbox_ready.set()
        try:
            payload = await mailbox.receive()
            return JSONResponse(
                {
                    "invocation_id": request_invocation,
                    "epoch": request_epoch,
                    "result": payload,
                }
            )
        finally:
            mailboxes.pop(request_invocation, None)

    app = Starlette(routes=[Route("/result", result_endpoint)])
    app.add_middleware(
        TrustedInvocationContextMiddleware,
        contexts={b"Bearer synthetic-test-context": (invocation_id, 1)},
    )

    async def resolve(payload_ref: str) -> str:
        return f"resolved:{payload_ref}"

    async def send(result_invocation: str, result_epoch: int, payload: Any) -> None:
        mailboxes[result_invocation].publish(result_invocation, result_epoch, payload)
        # A concurrent context switch remains excluded through the callback.
        with pytest.raises(ActiveDeliveryGateError):
            fence.transition(binding("d"))

    dispatcher = ContextBoundDeliveryDispatcher(fence, resolve_payload=resolve, send=send)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
    ) as http:
        request_task = asyncio.create_task(
            http.get("/result", headers={"Authorization": "Bearer synthetic-test-context"})
        )
        await asyncio.wait_for(mailbox_ready.wait(), timeout=2)
        dispatch_result = await dispatcher.deliver_next("recipient-worker")
        mailboxes[invocation_id].settle(dispatch_result.status)
        response = await asyncio.wait_for(request_task, timeout=2)

    assert dispatch_result.status == "sent"
    assert dispatch_result.delivery_id == delivery_id
    assert response.status_code == 200
    assert response.json() == {
        "invocation_id": invocation_id,
        "epoch": 1,
        "result": f"resolved:secure-result://{invocation_id}",
    }
    assert fence.delivery_status(delivery_id) == "sent"
    assert fence.epoch == 1
    assert fence.transition(binding("d")).current_epoch == 2


@pytest.mark.anyio
async def test_mailbox_rejects_a_result_for_a_different_invocation(tmp_path):
    fence = SQLiteContextEpochFence(tmp_path / "wrong-invocation.sqlite3", binding())
    invocation_id = "invoke-original"
    enqueue(fence, invocation_id)
    intent = fence.claim_delivery("worker")
    assert intent is not None
    assert fence.begin_delivery(intent).allowed
    mailbox = InvocationEpochMailbox(fence, invocation_id="invoke-other", epoch=1)

    with pytest.raises(RecipientResultRejected) as caught:
        mailbox.publish(invocation_id, 1, {"secret": "must-not-cross"})

    assert "invocation_id_mismatch" in caught.value.verdict.stale_reasons
    fence.finish_delivery(intent, outcome="unknown")
    mailbox.settle("unknown")
    assert fence.delivery_status(intent.delivery_id) == "unknown"
    with pytest.raises(RecipientDeliveryNotSent):
        await mailbox.receive()


@pytest.mark.anyio
async def test_mailbox_rejects_old_result_after_aba_transition(tmp_path):
    fence = SQLiteContextEpochFence(tmp_path / "aba-recipient.sqlite3", binding("a"))
    invocation_id = "invoke-aba"
    delivery_id = enqueue(fence, invocation_id)
    intent = fence.claim_delivery("worker")
    assert intent is not None
    assert fence.begin_delivery(intent).allowed
    mailbox = InvocationEpochMailbox(fence, invocation_id=invocation_id, epoch=1)
    mailbox.publish(invocation_id, 1, {"result": "from-A"})
    assert fence.finish_delivery(intent, outcome="sent")
    assert fence.delivery_status(delivery_id) == "sent"
    mailbox.settle("sent")

    assert fence.transition(binding("d")).current_epoch == 2
    assert fence.transition(binding("a")).current_epoch == 3

    with pytest.raises(RecipientResultRejected) as caught:
        await mailbox.receive()

    assert caught.value.verdict.current_epoch == 3
    assert "epoch_advanced" in caught.value.verdict.stale_reasons


@pytest.mark.anyio
async def test_mailbox_rejects_epoch_mismatch_even_when_binding_is_unchanged(tmp_path):
    fence = SQLiteContextEpochFence(tmp_path / "wrong-epoch.sqlite3", binding())
    invocation_id = "invoke-epoch"
    enqueue(fence, invocation_id)
    intent = fence.claim_delivery("worker")
    assert intent is not None
    assert fence.begin_delivery(intent).allowed
    mailbox = InvocationEpochMailbox(fence, invocation_id=invocation_id, epoch=2)

    with pytest.raises(RecipientResultRejected) as caught:
        mailbox.publish(invocation_id, 1, "stale")

    assert "recipient_epoch_mismatch" in caught.value.verdict.stale_reasons
    fence.finish_delivery(intent, outcome="unknown")
    mailbox.settle("unknown")


@pytest.mark.anyio
async def test_busy_dispatch_does_not_release_or_strand_the_request(tmp_path):
    fence = SQLiteContextEpochFence(tmp_path / "busy-recipient.sqlite3", binding())
    mailbox = InvocationEpochMailbox(fence, invocation_id="invoke-busy", epoch=1)

    mailbox.settle("busy")

    with pytest.raises(RecipientDeliveryNotSent) as caught:
        await mailbox.receive()

    assert caught.value.settlement == "busy"


@pytest.mark.anyio
async def test_mailbox_withholds_published_payload_when_dispatch_is_ambiguous(tmp_path):
    fence = SQLiteContextEpochFence(tmp_path / "ambiguous-recipient.sqlite3", binding())
    invocation_id = "invoke-ambiguous"
    enqueue(fence, invocation_id)
    mailbox = InvocationEpochMailbox(fence, invocation_id=invocation_id, epoch=1)

    async def resolve(payload_ref: str) -> str:
        return f"resolved:{payload_ref}"

    async def send(result_invocation: str, result_epoch: int, payload: Any) -> None:
        mailbox.publish(result_invocation, result_epoch, payload)
        raise RuntimeError("transport outcome is ambiguous after publication")

    dispatcher = ContextBoundDeliveryDispatcher(fence, resolve_payload=resolve, send=send)
    outcome = await dispatcher.deliver_next("ambiguous-worker")

    assert outcome.status == "unknown"
    assert outcome.invocation_id == invocation_id
    mailbox.settle(outcome.status)

    with pytest.raises(RecipientDeliveryNotSent) as caught:
        await mailbox.receive()

    assert caught.value.settlement == "unknown"
