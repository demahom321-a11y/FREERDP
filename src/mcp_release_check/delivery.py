"""Host-side dispatcher for context-bound MCP invocation results.

The dispatcher keeps a durable per-fence dispatch gate active for the complete
awaited send. Context transitions fail fast while a send is active; a crashed
worker's expired gate becomes UNKNOWN rather than replayable.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Literal

from .sqlite_fence import ActiveDeliveryGateError, DeliveryIntent, SQLiteContextEpochFence

DeliveryStatus = Literal["empty", "busy", "discarded", "sent", "unknown"]


@dataclass(frozen=True, slots=True)
class DeliveryDispatchResult:
    status: DeliveryStatus
    delivery_id: str | None = None
    invocation_id: str | None = None
    epoch: int | None = None
    reason: str | None = None


class ContextBoundDeliveryDispatcher:
    """Resolve opaque payload references and send only under an active Epoch gate.

    "resolve_payload" must return the payload from the host's protected result
    store. "send" must await the real transport write until it has completed;
    it must not detach a background write task. A heartbeat renews the durable
    dispatch gate while the send is awaiting I/O.

    The gate is shared by processes through SQLite. A context transition during
    a send raises ActiveDeliveryGateError; the caller must not activate the new
    identity until that transition is committed. A crashed sender's expired
    gate is settled as UNKNOWN and is never automatically replayed.
    """

    def __init__(
        self,
        fence: SQLiteContextEpochFence,
        *,
        resolve_payload: Callable[[str], Any],
        send: Callable[[str, int, Any], Awaitable[None]],
        heartbeat_interval_seconds: float | None = None,
    ) -> None:
        self._fence = fence
        self._resolve_payload = resolve_payload
        self._send = send
        interval = (
            fence.dispatch_lease_seconds / 3
            if heartbeat_interval_seconds is None
            else heartbeat_interval_seconds
        )
        if (
            not isinstance(interval, int | float)
            or isinstance(interval, bool)
            or not 0 < interval < fence.dispatch_lease_seconds
        ):
            raise ValueError(
                "heartbeat_interval_seconds must be positive and shorter than the dispatch lease"
            )
        self._heartbeat_interval = float(interval)

    async def _heartbeat(self, intent: DeliveryIntent, lost: asyncio.Event) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_interval)
            try:
                renewed = self._fence.renew_delivery_dispatch(intent)
            except Exception:
                renewed = False
            if not renewed:
                lost.set()
                return

    async def deliver_next(self, worker_id: str) -> DeliveryDispatchResult:
        """Deliver at most one queue item and return its durable outcome."""
        intent = self._fence.claim_delivery(worker_id)
        if intent is None:
            return DeliveryDispatchResult(status="empty")

        try:
            payload = self._resolve_payload(intent.payload_ref)
            if inspect.isawaitable(payload):
                payload = await payload
        except BaseException:
            self._fence.abandon_delivery_claim(intent)
            raise

        try:
            verdict = self._fence.begin_delivery(intent)
        except ActiveDeliveryGateError as exc:
            self._fence.abandon_delivery_claim(intent)
            return DeliveryDispatchResult(
                status="busy",
                delivery_id=intent.delivery_id,
                invocation_id=intent.invocation_id,
                epoch=intent.epoch,
                reason=f"active_delivery:{exc.delivery_id}",
            )
        if not verdict.allowed:
            return DeliveryDispatchResult(
                status="discarded",
                delivery_id=intent.delivery_id,
                invocation_id=intent.invocation_id,
                epoch=intent.epoch,
                reason=";".join(verdict.stale_reasons) or verdict.decision.value,
            )

        lost = asyncio.Event()
        try:
            send_awaitable = self._send(intent.invocation_id, intent.epoch, payload)
            if not inspect.isawaitable(send_awaitable):
                self._fence.finish_delivery(intent, outcome="unknown")
                return DeliveryDispatchResult(
                    status="unknown",
                    delivery_id=intent.delivery_id,
                    invocation_id=intent.invocation_id,
                    epoch=intent.epoch,
                    reason="send_callback_not_awaitable",
                )
            send_task = asyncio.ensure_future(send_awaitable)
        except BaseException:
            self._fence.finish_delivery(intent, outcome="unknown")
            raise

        heartbeat_task = asyncio.create_task(self._heartbeat(intent, lost))
        lost_task = asyncio.create_task(lost.wait())
        try:
            done, _ = await asyncio.wait(
                (send_task, lost_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_task in done and lost.is_set():
                send_task.cancel()
                with suppress(BaseException):
                    await send_task
                self._fence.finish_delivery(intent, outcome="unknown")
                return DeliveryDispatchResult(
                    status="unknown",
                    delivery_id=intent.delivery_id,
                    invocation_id=intent.invocation_id,
                    epoch=intent.epoch,
                    reason="dispatch_lease_lost",
                )

            try:
                await send_task
            except asyncio.CancelledError:
                self._fence.finish_delivery(intent, outcome="unknown")
                raise
            except Exception as exc:
                self._fence.finish_delivery(intent, outcome="unknown")
                return DeliveryDispatchResult(
                    status="unknown",
                    delivery_id=intent.delivery_id,
                    invocation_id=intent.invocation_id,
                    epoch=intent.epoch,
                    reason=f"send_failed:{type(exc).__name__}",
                )

            if not self._fence.finish_delivery(intent, outcome="sent"):
                return DeliveryDispatchResult(
                    status="unknown",
                    delivery_id=intent.delivery_id,
                    invocation_id=intent.invocation_id,
                    epoch=intent.epoch,
                    reason="dispatch_lease_lost_before_settlement",
                )
            return DeliveryDispatchResult(
                status="sent",
                delivery_id=intent.delivery_id,
                invocation_id=intent.invocation_id,
                epoch=intent.epoch,
            )
        except asyncio.CancelledError:
            send_task.cancel()
            with suppress(BaseException):
                await send_task
            self._fence.finish_delivery(intent, outcome="unknown")
            raise
        finally:
            heartbeat_task.cancel()
            lost_task.cancel()
            with suppress(BaseException):
                await heartbeat_task
            with suppress(BaseException):
                await lost_task
