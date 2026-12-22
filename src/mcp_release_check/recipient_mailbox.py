"""Invocation-scoped result mailbox with a recipient-side epoch gate.

The mailbox is a same-process, event-loop-local final recipient. Durable
authorization is checked by the shared SQLite epoch authority at publication
and again at consumption. The payload itself is never persisted by this module.
"""

from __future__ import annotations

import asyncio
from typing import Any

from .sqlite_fence import FenceVerdict, SQLiteContextEpochFence


class RecipientResultRejected(RuntimeError):
    """The final recipient refused a result for another or stale invocation."""

    def __init__(self, verdict: FenceVerdict) -> None:
        super().__init__(
            "Recipient result rejected: "
            f"{verdict.decision.value} ({', '.join(verdict.stale_reasons) or 'not authorized'})."
        )
        self.verdict = verdict


class InvocationEpochMailbox:
    """One bounded mailbox bound to a trusted request's invocation ID and epoch.

    Construct this object only after trusted host middleware has established the
    request's invocation identity and current epoch. A dispatcher callback must
    resolve the mailbox by invocation ID and call publish() synchronously, without
    awaiting between the authority check and the in-memory enqueue.

    receive() checks the durable authority a second time before returning the
    payload to request code. The mailbox is process-local; a cross-process or
    cross-host broker must implement equivalent recipient-side checks where the
    result is finally consumed.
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
        if self._published:
            raise RuntimeError("This invocation mailbox already has a published result.")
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

    async def receive(self) -> Any:
        """Return the single result only if this invocation is still current."""
        async with self._receive_lock:
            if self._received:
                raise RuntimeError("This invocation mailbox result was already consumed.")
            invocation_id, epoch, payload = await self._queue.get()
            verdict = self._fence.authorize_recipient_consumption(
                invocation_id=invocation_id,
                epoch=epoch,
                expected_invocation_id=self._invocation_id,
                expected_epoch=self._epoch,
            )
            self._received = True
            if not verdict.allowed:
                raise RecipientResultRejected(verdict)
            return payload
