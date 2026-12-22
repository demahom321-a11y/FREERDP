"""Invocation-scoped result mailbox with a recipient-side epoch gate.

The mailbox is a same-process, event-loop-local final recipient. Durable
authorization is checked by the shared SQLite epoch authority at publication
and again at consumption. The payload itself is never persisted by this module.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from .sqlite_fence import FenceVerdict, SQLiteContextEpochFence

DeliverySettlement = Literal["sent", "unknown", "discarded", "busy"]


class RecipientResultRejected(RuntimeError):
    """The final recipient refused a result for another or stale invocation."""

    def __init__(self, verdict: FenceVerdict) -> None:
        super().__init__(
            "Recipient result rejected: "
            f"{verdict.decision.value} ({', '.join(verdict.stale_reasons) or 'not authorized'})."
        )
        self.verdict = verdict


class RecipientDeliveryNotSent(RuntimeError):
    """The dispatcher did not settle the published delivery as sent."""

    def __init__(self, invocation_id: str, settlement: str) -> None:
        super().__init__(
            f"Recipient delivery for {invocation_id!r} settled as {settlement!r}, not 'sent'."
        )
        self.invocation_id = invocation_id
        self.settlement = settlement


class InvocationEpochMailbox:
    """One bounded mailbox bound to a trusted request's invocation ID and epoch.

    Construct this object only after trusted host middleware has established the
    request's invocation identity and current epoch. The dispatcher's send
    callback must resolve the mailbox by invocation ID and call publish()
    synchronously, without awaiting between the authority check and the in-memory
    enqueue.

    After deliver_next() returns, the dispatcher owner must call settle() with
    that delivery's status. A receiver waits for this explicit settlement signal,
    then re-checks the durable authority immediately before releasing the payload.
    The mailbox is process-local; a cross-process or cross-host broker must
    implement equivalent recipient-side checks at its final consumer.
    """

    def __init__(
        self,
        fence: SQLiteContextEpochFence,
        *,
        invocation_id: str,
        epoch: int,
    ) -> None:
        SQLiteContextEpochFence._validate_recipient_scope(invocation_id, epoch)
        self._fence = fence
        self._invocation_id = invocation_id
        self._epoch = epoch
        self._queue: asyncio.Queue[tuple[str, int, Any]] = asyncio.Queue(maxsize=1)
        self._receive_lock = asyncio.Lock()
        self._settled = asyncio.Event()
        self._settlement: DeliverySettlement | Literal["rejected"] | None = None
        self._settlement_verdict: FenceVerdict | None = None
        self._published = False
        self._received = False

    @property
    def invocation_id(self) -> str:
        return self._invocation_id

    @property
    def epoch(self) -> int:
        return self._epoch

    def publish(self, invocation_id: str, epoch: int, payload: Any) -> None:
        """Queue one result only while its exact recipient context is current."""
        if self._published or self._settled.is_set():
            raise RuntimeError("This invocation mailbox is already settled or published.")
        verdict = self._fence.authorize_recipient_publication(
            invocation_id=invocation_id,
            epoch=epoch,
            expected_invocation_id=self._invocation_id,
            expected_epoch=self._epoch,
        )
        if not verdict.allowed:
            raise RecipientResultRejected(verdict)
        try:
            self._queue.put_nowait((invocation_id, epoch, payload))
        except asyncio.QueueFull as exc:
            raise RuntimeError("Invocation mailbox is full.") from exc
        self._published = True

    def settle(self, outcome: DeliverySettlement) -> None:
        """Release a waiting receiver only after the dispatcher has settled.

        Call this after ContextBoundDeliveryDispatcher.deliver_next() returns,
        using its exact status. For 'sent', this method checks the durable sent
        row once; receive() performs the final check again immediately before
        exposing the payload to request code.
        """
        if outcome not in ("sent", "unknown", "discarded", "busy"):
            raise ValueError("outcome must be 'sent', 'unknown', 'discarded', or 'busy'")
        if self._settled.is_set():
            raise RuntimeError("This invocation mailbox is already settled.")
        if outcome == "sent":
            if not self._published:
                raise RuntimeError("Cannot settle as sent before a result is published.")
            verdict = self._fence.authorize_recipient_consumption(
                invocation_id=self._invocation_id,
                epoch=self._epoch,
                expected_invocation_id=self._invocation_id,
                expected_epoch=self._epoch,
            )
            if verdict.allowed:
                self._settlement = "sent"
            else:
                self._settlement = "rejected"
                self._settlement_verdict = verdict
        else:
            self._settlement = outcome
        self._settled.set()

    async def receive(self) -> Any:
        """Return the single result only if this invocation is still current."""
        async with self._receive_lock:
            if self._received:
                raise RuntimeError("This invocation mailbox result was already consumed.")
            await self._settled.wait()
            self._received = True
            if self._settlement == "rejected":
                if self._settlement_verdict is None:
                    raise RuntimeError("Rejected settlement is missing its authority verdict.")
                raise RecipientResultRejected(self._settlement_verdict)
            if self._settlement != "sent":
                raise RecipientDeliveryNotSent(
                    self._invocation_id,
                    self._settlement or "unsettled",
                )
            invocation_id, epoch, payload = await self._queue.get()
            verdict = self._fence.authorize_recipient_consumption(
                invocation_id=invocation_id,
                epoch=epoch,
                expected_invocation_id=self._invocation_id,
                expected_epoch=self._epoch,
            )
            if not verdict.allowed:
                raise RecipientResultRejected(verdict)
            return payload
