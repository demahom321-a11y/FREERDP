from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import anyio
import httpx2
import pytest
from mcp import Client, ConnectionClosedError, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import (
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    InputRequiredResult,
    ListToolsResult,
    Tool,
)

from mcp_release_check.client_adapter import (
    ContextFencedMCPClient,
    OperationEffect,
    StaleContextOperationError,
    ToolRetryBlockedError,
    UnfencedMCPRequestError,
)
from mcp_release_check.context_fence import ContextBinding, ContextEpochFence
from mcp_release_check.sqlite_fence import SQLiteContextEpochFence


def binding(auth: str = "a") -> ContextBinding:
    return ContextBinding(
        authorization_context_fingerprint=auth * 64,
        server_identity_fingerprint="b" * 64,
        protocol_revision="2026-07-28",
        tool_catalog_fingerprint="c" * 64,
    )


@asynccontextmanager
async def connected(
    server: MCPServer,
    fence: ContextEpochFence,
    middleware: list[Any] | None = None,
    elicitation_callback: Any = None,
):
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=["mcp.test"]),
    )
    async with server.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http:
            transport = streamable_http_client("http://mcp.test/mcp", http_client=http)
            raw = Client(
                transport,
                mode="2026-07-28",
                middleware=middleware,
                elicitation_callback=elicitation_callback,
                validate_tool_results=False,
            )
            async with ContextFencedMCPClient(raw, fence) as client:
                yield client, raw


@pytest.mark.anyio
async def test_streamable_http_discards_an_inflight_mutating_result_after_context_change():
    entered, release = anyio.Event(), anyio.Event()
    calls = 0
    server = MCPServer("EpochFenceHTTP")

    @server.tool()
    async def mutate() -> str:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return "effect completed"

    fence = ContextEpochFence(binding())
    errors: list[BaseException] = []
    results: list[Any] = []
    async with connected(server, fence) as (client, _raw):

        async def invoke() -> None:
            try:
                results.append(await client.call_tool("mutate", effect=OperationEffect.MUTATING))
            except BaseException as exc:
                errors.append(exc)

        async with anyio.create_task_group() as group:
            group.start_soon(invoke)
            with anyio.fail_after(10):
                await entered.wait()
            fence.transition(binding("d"))
            release.set()

    assert calls == 1 and results == []
    assert len(errors) == 1 and isinstance(errors[0], StaleContextOperationError)
    assert errors[0].remote_outcome == "unknown"
    assert errors[0].automatic_retry_performed is False
    assert "authorization_context" in errors[0].changed_dimensions


@pytest.mark.anyio
async def test_transition_while_middleware_waits_prevents_transport_dispatch():
    paused, resume = anyio.Event(), anyio.Event()
    server_calls = 0
    server = MCPServer("EpochFencePreflight")

    @server.tool()
    async def mutate() -> str:
        nonlocal server_calls
        server_calls += 1
        return "done"

    async def pause(message: Any, call_next: Any) -> Any:
        if message.method == "tools/call":
            paused.set()
            await resume.wait()
        return await call_next(message)

    fence = ContextEpochFence(binding())
    errors: list[BaseException] = []
    async with connected(server, fence, middleware=[pause]) as (client, _raw):

        async def invoke() -> None:
            try:
                await client.call_tool("mutate", effect=OperationEffect.MUTATING)
            except BaseException as exc:
                errors.append(exc)

        async with anyio.create_task_group() as group:
            group.start_soon(invoke)
            with anyio.fail_after(10):
                await paused.wait()
            fence.transition(binding("d"))
            resume.set()

    assert server_calls == 0
    assert len(errors) == 1 and isinstance(errors[0], StaleContextOperationError)
    assert errors[0].phase == "before_dispatch"
    assert errors[0].remote_outcome == "not_dispatched"


@pytest.mark.anyio
async def test_context_change_during_mrtr_callback_aborts_continuation():
    callback_entered, release_callback = anyio.Event(), anyio.Event()
    server_rounds = 0
    server = MCPServer("EpochFenceMRTR")
    schema = {
        "type": "object",
        "properties": {"confirm": {"type": "boolean"}},
        "required": ["confirm"],
    }

    @server.tool()
    async def staged_action(ctx: Context) -> str | InputRequiredResult:
        nonlocal server_rounds
        server_rounds += 1
        if ctx.input_responses is None:
            prompt = ElicitRequest(
                params=ElicitRequestFormParams(message="Confirm?", requested_schema=schema)
            )
            return InputRequiredResult(input_requests={"confirm": prompt}, request_state="pending")
        return "completed"

    async def on_elicit(_context: Any, _params: Any) -> ElicitResult:
        callback_entered.set()
        await release_callback.wait()
        return ElicitResult(action="accept", content={"confirm": True})

    fence = ContextEpochFence(binding())
    errors: list[BaseException] = []
    async with connected(server, fence, elicitation_callback=on_elicit) as (client, _raw):

        async def invoke() -> None:
            try:
                await client.call_tool("staged_action", effect=OperationEffect.MUTATING)
            except BaseException as exc:
                errors.append(exc)

        async with anyio.create_task_group() as group:
            group.start_soon(invoke)
            with anyio.fail_after(10):
                await callback_entered.wait()
            fence.transition(binding("d"))
            release_callback.set()

    assert server_rounds == 1
    assert len(errors) == 1 and isinstance(errors[0], MCPError)
    assert errors[0].error.data["reason"] == "stale_context_operation"
    assert errors[0].error.data["phase"] == "after_input_callback"
    assert errors[0].error.data["remoteOutcome"] == "unknown"


@pytest.mark.anyio
async def test_sdk_cache_is_disabled_and_direct_protected_calls_fail_closed():
    server = MCPServer("EpochFenceCache")
    fence = ContextEpochFence(binding())
    async with connected(server, fence) as (client, raw):
        assert raw.cache is None
        await client.list_tools()
        with pytest.raises(UnfencedMCPRequestError):
            await raw.list_tools()


@pytest.mark.anyio
async def test_lost_reply_cannot_trigger_a_second_mutating_send():
    server_calls = 0
    dropped = False
    server = MCPServer("EpochFenceRetry")

    @server.tool()
    async def write_once() -> str:
        nonlocal server_calls
        server_calls += 1
        return "written"

    async def lose_reply(message: Any, call_next: Any) -> Any:
        nonlocal dropped
        if message.method != "tools/call":
            return await call_next(message)
        try:
            result = await call_next(message)
            if not dropped:
                dropped = True
                raise ConnectionClosedError(-32000, "simulated response loss after execution")
            return result
        except ConnectionClosedError:
            return await call_next(message)

    fence = ContextEpochFence(binding())
    async with connected(server, fence, middleware=[lose_reply]) as (client, _raw):
        with pytest.raises(ToolRetryBlockedError):
            await client.call_tool("write_once", effect=OperationEffect.MUTATING)

    assert dropped is True
    assert server_calls == 1


@pytest.mark.anyio
async def test_tools_list_pages_reject_cursor_loops_duplicate_tools_and_page_cap():
    server = MCPServer("EpochFencePages")
    fence = ContextEpochFence(binding())
    async with connected(server, fence) as (client, _raw):
        client._client.list_tools = AsyncMock(
            side_effect=[
                ListToolsResult(tools=[], next_cursor="cursor-1"),
                ListToolsResult(tools=[], next_cursor="cursor-1"),
            ]
        )
        with pytest.raises(RuntimeError, match="repeated"):
            await client.list_tools_pages()

        tool = Tool(name="lookup", description="", input_schema={"type": "object"})
        client._client.list_tools = AsyncMock(
            side_effect=[
                ListToolsResult(tools=[tool], next_cursor="cursor-2"),
                ListToolsResult(tools=[tool]),
            ]
        )
        with pytest.raises(RuntimeError, match="Duplicate tool"):
            await client.list_tools_pages()

        client._client.list_tools = AsyncMock(
            return_value=ListToolsResult(tools=[], next_cursor="more")
        )
        with pytest.raises(RuntimeError, match="page limit"):
            await client.list_tools_pages(max_pages=1)


@pytest.mark.anyio
async def test_streamable_http_adapter_uses_a_shared_sqlite_epoch_authority(tmp_path):
    entered, release = anyio.Event(), anyio.Event()
    calls = 0
    database = tmp_path / "shared-fence.sqlite3"
    fence = SQLiteContextEpochFence(database, binding(), fence_key="conversation-opaque-id")
    server = MCPServer("SQLiteEpochFenceHTTP")

    @server.tool()
    async def mutate() -> str:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return "effect completed"

    errors: list[BaseException] = []
    results: list[Any] = []
    async with connected(server, fence) as (client, _raw):

        async def invoke() -> None:
            try:
                results.append(
                    await client.call_tool("mutate", effect=OperationEffect.MUTATING)
                )
            except BaseException as exc:
                errors.append(exc)

        async with anyio.create_task_group() as group:
            group.start_soon(invoke)
            with anyio.fail_after(10):
                await entered.wait()
            # A second authority instance models a separate worker/process connection.
            other_worker = SQLiteContextEpochFence(
                database,
                binding(),
                fence_key="conversation-opaque-id",
            )
            other_worker.transition(binding(authorization="g"))
            release.set()

    assert calls == 1
    assert results == []
    assert len(errors) == 1 and isinstance(errors[0], StaleContextOperationError)
    assert errors[0].remote_outcome == "unknown"
    assert fence.epoch == 2
