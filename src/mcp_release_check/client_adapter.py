"""Fail-closed integration with the pinned official MCP Python SDK.

The SDK middleware is provisional. Its response cache is disabled because cache
hits bypass middleware. This adapter guards one high-level tools/call operation
across MRTR rounds and rejects unsupported SDK extension pipelines.
"""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Literal, TypeVar

from mcp_types import INVALID_REQUEST, ErrorData

from .context_fence import ContextEpochFence, FenceDecision, OperationLease

T = TypeVar("T")
SUPPORTED_SDK_VERSIONS = frozenset({"2.4.0", "2.4.1"})


class OperationEffect(StrEnum):
    READ_ONLY = "read_only"
    MUTATING = "mutating"
    UNKNOWN = "unknown"


class UnfencedMCPRequestError(RuntimeError):
    pass


class ToolRetryBlockedError(RuntimeError):
    """The remote outcome may be unknown; reconcile before another mutating send."""

    def __init__(self, operation_id: str) -> None:
        super().__init__(f"Retry blocked for {operation_id!r}; reconcile the remote outcome.")
        self.operation_id = operation_id
        self.remote_outcome = "unknown"
        self.retry_performed = False


class ToolCatalogRefreshRequiredError(RuntimeError):
    """HEADER_MISMATCH requires a new catalog binding and a new operation lease."""

    def __init__(self, operation_id: str) -> None:
        super().__init__(
            f"Refresh the catalog and establish a new context lease for {operation_id!r}."
        )
        self.operation_id = operation_id
        self.remote_outcome = "unknown"
        self.retry_performed = False


class StaleContextOperationError(RuntimeError):
    def __init__(
        self,
        *,
        operation_id: str,
        method: str,
        phase: str,
        remote_outcome: str,
        captured_epoch: int,
        current_epoch: int,
        changed_dimensions: tuple[str, ...],
    ) -> None:
        super().__init__(f"{operation_id!r} fenced at {phase}; remote outcome={remote_outcome}.")
        self.operation_id = operation_id
        self.method = method
        self.phase = phase
        self.remote_outcome = remote_outcome
        self.captured_epoch = captured_epoch
        self.current_epoch = current_epoch
        self.changed_dimensions = changed_dimensions
        self.automatic_retry_performed = False


@dataclass(slots=True)
class _Active:
    lease: OperationLease
    method: Literal["tools/call", "tools/list"]
    effect: OperationEffect
    signature: bytes | None = None
    signature_key: bytes | None = None
    dispatched: bool = False
    send_count: int = 0
    preflight_count: int = 0
    mrtr_permit: bool = False


class ContextFencedMCPClient:
    """Fence Python SDK tools/call and tools/list; all other methods pass through."""

    _PROTECTED = frozenset({"tools/call", "tools/list"})

    def __init__(self, client: Any, fence: ContextEpochFence) -> None:
        try:
            actual = version("mcp")
        except PackageNotFoundError as exc:
            raise RuntimeError("Install the mcp-adapter extra first.") from exc
        if actual not in SUPPORTED_SDK_VERSIONS:
            supported = ", ".join(sorted(SUPPORTED_SDK_VERSIONS))
            raise RuntimeError(
                f"Requires a reviewed mcp SDK version ({supported}); found {actual}."
            )
        if getattr(client, "_entered", False):
            raise ValueError("Wrap the official Client before entering it.")
        if not hasattr(client, "middleware") or not hasattr(client, "cache"):
            raise TypeError("Expected an unentered official MCP Python SDK Client.")
        if getattr(client, "extensions", None):
            raise ValueError("SDK extensions are not yet supported by this fenced adapter.")

        self._client = client
        self._fence = fence
        self._entered = False
        self._active: contextvars.ContextVar[_Active | None] = contextvars.ContextVar(
            f"mcp_rc_active_{id(self)}", default=None
        )
        self._middleware = (self._response_guard, *(client.middleware or ()), self._dispatch_guard)
        client.middleware = self._middleware
        self._callbacks: dict[str, Any] = {}
        for attr in ("sampling_callback", "elicitation_callback", "list_roots_callback"):
            callback = getattr(client, attr, None)
            if callback is not None:
                wrapped = self._guard_callback(callback, attr)
                setattr(client, attr, wrapped)
                self._callbacks[attr] = wrapped
        # The official SDK explicitly bypasses middleware on cache hits.
        client.cache = None

    async def __aenter__(self) -> ContextFencedMCPClient:
        if self._entered:
            raise RuntimeError("Adapter is already entered.")
        if self._client.middleware is not self._middleware or self._client.cache is not None:
            raise RuntimeError("Wrapped SDK middleware/cache configuration was changed.")
        if getattr(self._client, "extensions", None):
            raise RuntimeError("SDK extensions are not supported by this adapter.")
        if any(getattr(self._client, k, None) is not v for k, v in self._callbacks.items()):
            raise RuntimeError("A guarded SDK callback was replaced.")
        await self._client.__aenter__()
        self._entered = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        self._entered = False
        return await self._client.__aexit__(exc_type, exc, tb)

    @property
    def fence(self) -> ContextEpochFence:
        return self._fence

    def _active_for(self, method: str) -> _Active:
        active = self._active.get()
        if active is None or active.method != method:
            raise UnfencedMCPRequestError(f"Protected {method} bypassed its high-level adapter.")
        return active

    @staticmethod
    def _tool_signature(name: str, arguments: Mapping[str, Any], key: bytes) -> bytes:
        try:
            body = json.dumps(
                {"name": name, "arguments": dict(arguments)},
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode()
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise ValueError("Tool name and arguments must be finite JSON data.") from exc
        return hmac.new(key, body, hashlib.sha256).digest()

    def _matches_intent(self, active: _Active, params: Mapping[str, Any]) -> bool:
        if active.signature is None or active.signature_key is None:
            return False
        args = params.get("arguments") or {}
        name = params.get("name")
        if not isinstance(name, str) or not isinstance(args, Mapping):
            return False
        candidate = self._tool_signature(name, args, active.signature_key)
        return hmac.compare_digest(candidate, active.signature)

    def _raise_stale(self, active: _Active, verdict: Any, phase: str) -> None:
        if verdict.decision is FenceDecision.ALLOW:
            return
        if not active.dispatched:
            outcome = "not_dispatched"
        elif active.method == "tools/call" and active.effect is not OperationEffect.READ_ONLY:
            outcome = "unknown"
        else:
            outcome = "stale_result_discarded"
        raise StaleContextOperationError(
            operation_id=active.lease.operation_id,
            method=active.method,
            phase=phase,
            remote_outcome=outcome,
            captured_epoch=verdict.captured_epoch,
            current_epoch=verdict.current_epoch,
            changed_dimensions=verdict.stale_reasons,
        )

    def _publish(self, active: _Active, result: Any, phase: str) -> Any:
        published: list[Any] = []
        verdict, _ = self._fence.commit_if_current(
            active.lease, boundary="result_delivery", commit=lambda: published.append(result)
        )
        self._raise_stale(active, verdict, phase)
        return published[0]

    async def _dispatch_guard(self, message: Any, call_next: Callable[..., Awaitable[Any]]) -> Any:
        if message.is_notification or message.method not in self._PROTECTED:
            return await call_next(message)
        active = self._active_for(message.method)
        continuation = False
        if message.method == "tools/call":
            if not self._matches_intent(active, message.params):
                raise RuntimeError("Middleware changed the host-bound tool name or arguments.")
            if active.send_count and active.effect is not OperationEffect.READ_ONLY:
                continuation = (
                    "inputResponses" in message.params or "requestState" in message.params
                )
                if not (active.mrtr_permit and continuation):
                    raise ToolRetryBlockedError(active.lease.operation_id)

        def record_dispatch_permit() -> None:
            active.preflight_count += 1
            active.dispatched = True
            if message.method == "tools/call":
                active.send_count += 1
                if continuation:
                    active.mrtr_permit = False

        verdict, _ = self._fence.commit_if_current(
            active.lease,
            boundary="request_dispatch",
            commit=record_dispatch_permit,
        )
        self._raise_stale(active, verdict, "before_dispatch")
        try:
            result = await call_next(message)
        except Exception as exc:
            verdict = self._fence.authorize_release(active.lease, boundary="result_delivery")
            self._raise_stale(active, verdict, "after_response")
            err = getattr(exc, "error", None)
            code = getattr(err, "code", getattr(exc, "code", None))
            if active.method == "tools/call" and code == -32020:
                raise ToolCatalogRefreshRequiredError(active.lease.operation_id) from exc
            raise
        if message.method == "tools/call" and result.get("resultType") == "input_required":
            active.mrtr_permit = True
        return self._publish(active, result, "after_response")

    async def _response_guard(self, message: Any, call_next: Callable[..., Awaitable[Any]]) -> Any:
        if message.is_notification or message.method not in self._PROTECTED:
            return await call_next(message)
        active = self._active_for(message.method)
        count = active.preflight_count
        result = await call_next(message)
        if count == active.preflight_count:
            raise UnfencedMCPRequestError("Middleware short-circuited a protected MCP request.")
        return self._publish(active, result, "after_response")

    def _stale_callback_error(self, active: _Active, verdict: Any, phase: str) -> ErrorData | None:
        try:
            self._raise_stale(active, verdict, phase)
        except StaleContextOperationError as exc:
            # ErrorData makes the SDK abort MRTR normally and cancel sibling input callbacks.
            return ErrorData(
                code=INVALID_REQUEST,
                message="MCP context changed while resolving input; continuation cancelled.",
                data={
                    "reason": "stale_context_operation",
                    "operationId": exc.operation_id,
                    "phase": exc.phase,
                    "remoteOutcome": exc.remote_outcome,
                    "capturedEpoch": exc.captured_epoch,
                    "currentEpoch": exc.current_epoch,
                },
            )
        return None

    def _guard_callback(self, callback: Callable[..., Awaitable[Any]], name: str):
        async def guarded(*args: Any, **kwargs: Any) -> Any:
            active = self._active.get()
            if active is None:
                raise UnfencedMCPRequestError(f"Unfenced server-initiated callback: {name}")
            before = self._fence.authorize_release(active.lease, boundary="result_delivery")
            refused = self._stale_callback_error(active, before, "before_input_dispatch")
            if refused is not None:
                return refused
            result = await callback(*args, **kwargs)
            published: list[Any] = []
            after, _ = self._fence.commit_if_current(
                active.lease, boundary="result_delivery", commit=lambda: published.append(result)
            )
            refused = self._stale_callback_error(active, after, "after_input_callback")
            return refused if refused is not None else published[0]

        guarded.__name__ = f"context_fenced_{name}"
        return guarded

    async def _invoke(
        self,
        method: Literal["tools/call", "tools/list"],
        effect: OperationEffect,
        call: Callable[[], Awaitable[T]],
        operation_id: str | None,
        *,
        tool_name: str | None = None,
        arguments: Mapping[str, Any] | None = None,
    ) -> T:
        if not self._entered:
            raise RuntimeError("Use the adapter inside 'async with'.")
        identifier = operation_id or f"{method}:{uuid.uuid4().hex}"
        key = secrets.token_bytes(32) if method == "tools/call" else None
        signature = self._tool_signature(tool_name, arguments or {}, key) if key else None
        lease = self._fence.begin_operation(identifier)
        active = _Active(lease, method, effect, signature, key)
        token = self._active.set(active)
        try:
            return self._publish(active, await call(), "before_return")
        finally:
            self._active.reset(token)
            self._fence.finish_operation(lease)

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        effect: OperationEffect | str = OperationEffect.UNKNOWN,
        operation_id: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return await self._invoke(
            "tools/call",
            OperationEffect(effect),
            lambda: self._client.call_tool(
                name,
                dict(arguments) if arguments is not None else None,
                **kwargs,
            ),
            operation_id,
            tool_name=name,
            arguments=arguments,
        )

    async def list_tools(self, *, operation_id: str | None = None, **kwargs: Any) -> Any:
        return await self._invoke(
            "tools/list",
            OperationEffect.READ_ONLY,
            lambda: self._client.list_tools(**kwargs),
            operation_id,
        )

    async def list_tools_pages(
        self,
        *,
        operation_id: str | None = None,
        max_pages: int = 128,
        **kwargs: Any,
    ) -> tuple[Any, ...]:
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or not 1 <= max_pages <= 128
        ):
            raise ValueError("max_pages must be an integer between 1 and 128")

        async def collect() -> tuple[Any, ...]:
            pages, cursors, names = [], set(), set()
            cursor = None
            for _ in range(max_pages):
                page = await self._client.list_tools(cursor=cursor, **kwargs)
                for tool in page.tools:
                    if tool.name in names:
                        raise RuntimeError(f"Duplicate tool name across pages: {tool.name!r}")
                    names.add(tool.name)
                pages.append(page)
                cursor = page.next_cursor
                if cursor is None:
                    return tuple(pages)
                if not isinstance(cursor, str) or cursor in cursors:
                    raise RuntimeError("Invalid or repeated tools/list continuation cursor.")
                cursors.add(cursor)
            raise RuntimeError(f"tools/list exceeded its {max_pages}-page limit.")

        return await self._invoke("tools/list", OperationEffect.READ_ONLY, collect, operation_id)
