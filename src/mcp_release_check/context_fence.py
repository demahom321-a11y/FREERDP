"""Monotonic fencing for MCP results that outlive their authorization context.

The fence is an integration-layer reference model. It does not authenticate
credentials or enforce server-side authorization. Hosts use fingerprints
produced by trusted middleware, bind each outbound operation to a lease, and
check that lease again before caching or delivering the result.
"""

from __future__ import annotations

import inspect
import re
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, TypeVar

_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
ReleaseBoundary = Literal["request_dispatch", "cache_write", "result_delivery"]
T = TypeVar("T")


class FenceDecision(StrEnum):
    ALLOW = "allow"
    DROP_STALE = "drop_stale"
    UNKNOWN_OPERATION = "unknown_operation"


@dataclass(frozen=True, slots=True)
class ContextBinding:
    """Non-secret identifiers for the security-relevant execution context.

    Each fingerprint is a 64-character lowercase hexadecimal encoding of a
    host-keyed HMAC-SHA-256 value computed by trusted authentication,
    server-discovery, and catalog-validation middleware. Raw tokens, claims,
    tenant names, and server URLs are deliberately absent.
    """

    authorization_context_fingerprint: str
    server_identity_fingerprint: str
    protocol_revision: str
    tool_catalog_fingerprint: str

    def __post_init__(self) -> None:
        for name in (
            "authorization_context_fingerprint",
            "server_identity_fingerprint",
            "tool_catalog_fingerprint",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or _FINGERPRINT.fullmatch(value) is None:
                raise ValueError(f"{name} must be a lowercase 64-character hexadecimal fingerprint")
        if not isinstance(self.protocol_revision, str) or not self.protocol_revision.strip():
            raise ValueError("protocol_revision must be a non-empty string")

    def changed_dimensions(self, other: ContextBinding) -> tuple[str, ...]:
        """Return changed axes in stable order, without exposing their values."""
        dimensions = (
            (
                "authorization_context",
                self.authorization_context_fingerprint,
                other.authorization_context_fingerprint,
            ),
            (
                "server_identity",
                self.server_identity_fingerprint,
                other.server_identity_fingerprint,
            ),
            ("protocol_revision", self.protocol_revision, other.protocol_revision),
            ("tool_catalog", self.tool_catalog_fingerprint, other.tool_catalog_fingerprint),
        )
        return tuple(name for name, old, new in dimensions if old != new)


@dataclass(frozen=True, slots=True)
class OperationLease:
    """Immutable snapshot captured immediately before an MCP request is sent."""

    operation_id: str
    lease_id: str
    fence_id: str
    epoch: int
    binding: ContextBinding


@dataclass(frozen=True, slots=True)
class ContextTransition:
    changed: bool
    previous_epoch: int
    current_epoch: int
    changed_dimensions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FenceVerdict:
    decision: FenceDecision
    boundary: ReleaseBoundary
    operation_id: str
    captured_epoch: int
    current_epoch: int
    stale_reasons: tuple[str, ...]

    @property
    def allowed(self) -> bool:
        return self.decision is FenceDecision.ALLOW


class ContextEpochFence:
    """Thread-safe, in-memory fence for asynchronous operation completion.

    A binding transition increments a monotonic epoch. An operation started
    under an earlier epoch is stale forever, even if the binding later returns
    to its original value (the ABA case).

    authorize_release is inspection only. The final local side effect MUST be
    performed inside commit_if_current so a context transition cannot race
    between the check and the synchronous cache write or delivery enqueue.
    The callback must be fast, local, and synchronous; it must not perform
    network I/O or await another task.
    """

    def __init__(self, initial_binding: ContextBinding) -> None:
        self._binding = initial_binding
        self._epoch = 1
        self._fence_id = secrets.token_hex(16)
        self._pending: dict[str, OperationLease] = {}
        self._lock = threading.RLock()
        self._commit_thread_id: int | None = None

    @property
    def epoch(self) -> int:
        with self._lock:
            return self._epoch

    @property
    def binding(self) -> ContextBinding:
        with self._lock:
            return self._binding

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def transition(self, new_binding: ContextBinding) -> ContextTransition:
        """Install a new binding and advance the epoch when any axis changes."""
        with self._lock:
            if self._commit_thread_id == threading.get_ident():
                raise RuntimeError("commit callbacks must not re-enter context transitions")
            previous_epoch = self._epoch
            changed_dimensions = self._binding.changed_dimensions(new_binding)
            if changed_dimensions:
                self._binding = new_binding
                self._epoch += 1
            return ContextTransition(
                changed=bool(changed_dimensions),
                previous_epoch=previous_epoch,
                current_epoch=self._epoch,
                changed_dimensions=changed_dimensions,
            )

    def begin_operation(self, operation_id: str) -> OperationLease:
        """Capture a lease before dispatch; duplicate pending ids are rejected."""
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ValueError("operation_id must be a non-empty string")
        with self._lock:
            if operation_id in self._pending:
                raise ValueError(f"operation_id is already pending: {operation_id}")
            lease = OperationLease(
                operation_id=operation_id,
                lease_id=secrets.token_hex(16),
                fence_id=self._fence_id,
                epoch=self._epoch,
                binding=self._binding,
            )
            self._pending[operation_id] = lease
            return lease

    def _verdict(self, lease: OperationLease, boundary: ReleaseBoundary) -> FenceVerdict:
        current_epoch = self._epoch
        known = self._pending.get(lease.operation_id)
        if lease.fence_id != self._fence_id or known != lease:
            return FenceVerdict(
                decision=FenceDecision.UNKNOWN_OPERATION,
                boundary=boundary,
                operation_id=lease.operation_id,
                captured_epoch=lease.epoch,
                current_epoch=current_epoch,
                stale_reasons=("lease_unknown_or_already_settled",),
            )

        changed_dimensions = lease.binding.changed_dimensions(self._binding)
        stale_reasons = list(changed_dimensions)
        if lease.epoch != current_epoch:
            stale_reasons.append("epoch_advanced")

        return FenceVerdict(
            decision=FenceDecision.DROP_STALE if stale_reasons else FenceDecision.ALLOW,
            boundary=boundary,
            operation_id=lease.operation_id,
            captured_epoch=lease.epoch,
            current_epoch=current_epoch,
            stale_reasons=tuple(stale_reasons),
        )

    @staticmethod
    def _validate_boundary(boundary: str) -> None:
        allowed = ("request_dispatch", "cache_write", "result_delivery")
        if boundary not in allowed:
            raise ValueError(f"unsupported release boundary: {boundary!r}")

    def authorize_release(
        self,
        lease: OperationLease,
        *,
        boundary: ReleaseBoundary,
    ) -> FenceVerdict:
        """Inspect whether a lease is current; this does not reserve a later commit."""
        self._validate_boundary(boundary)
        with self._lock:
            return self._verdict(lease, boundary)

    def commit_if_current(
        self,
        lease: OperationLease,
        *,
        boundary: Literal["request_dispatch", "cache_write", "result_delivery"],
        commit: Callable[[], T],
    ) -> tuple[FenceVerdict, T | None]:
        """Atomically check and perform one fast local commit under the fence lock.

        Use this for a short request-dispatch authorization, cache write, or
        context-bound delivery enqueue. For request dispatch, the callback must
        only record a local permit; perform network I/O after this method returns.
        A later context transition is ordered after that permit. If the lease is
        stale, commit is never called. Awaitable callbacks are rejected because
        holding this lock across await would block transitions.
        """
        self._validate_boundary(boundary)
        with self._lock:
            verdict = self._verdict(lease, boundary)
            if not verdict.allowed:
                return verdict, None

            previous_commit_thread_id = self._commit_thread_id
            self._commit_thread_id = threading.get_ident()
            try:
                result = commit()
                if inspect.isawaitable(result):
                    close = getattr(result, "close", None)
                    if callable(close):
                        close()
                    raise TypeError("commit callback must be synchronous and local")
                return verdict, result
            finally:
                self._commit_thread_id = previous_commit_thread_id

    def finish_operation(self, lease: OperationLease) -> bool:
        """Retire an operation lease after it has been released or discarded."""
        with self._lock:
            known = self._pending.get(lease.operation_id)
            if lease.fence_id != self._fence_id or known != lease:
                return False
            del self._pending[lease.operation_id]
            return True
