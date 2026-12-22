"""Dependency-light controls for the two DeerFlow MCP lifecycle root causes.

These tests reproduce the underlying Python concurrency mechanisms described
in upstream DeerFlow #5060 and #5172. They do not import or claim to test a live
DeerFlow deployment.
"""

from __future__ import annotations

import asyncio
import threading
import time

import pytest


def test_legacy_module_asyncio_lock_fails_when_contended_from_a_new_loop() -> None:
    module_lock = asyncio.Lock()

    async def bind_to_first_loop() -> None:
        await module_lock.acquire()
        waiter = asyncio.create_task(module_lock.acquire())
        await asyncio.sleep(0)  # Contention binds the lock to this event loop.
        module_lock.release()
        await waiter
        module_lock.release()

    asyncio.run(bind_to_first_loop())

    async def contend_from_second_loop() -> None:
        entered = asyncio.Event()
        release = asyncio.Event()

        async def initialize() -> None:
            async with module_lock:
                entered.set()
                await release.wait()

        first = asyncio.create_task(initialize())
        await entered.wait()
        second = asyncio.create_task(initialize())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second)

    with pytest.raises(RuntimeError, match="different event loop"):
        asyncio.run(contend_from_second_loop())


def test_loop_local_asyncio_lock_control_passes_across_successive_loops() -> None:
    async def initialize_twice_concurrently() -> None:
        loop_local_lock = asyncio.Lock()
        entered = asyncio.Event()
        release = asyncio.Event()
        call_count = 0

        async def initialize() -> None:
            nonlocal call_count
            async with loop_local_lock:
                call_count += 1
                entered.set()
                await release.wait()

        first = asyncio.create_task(initialize())
        await entered.wait()
        second = asyncio.create_task(initialize())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second)
        assert call_count == 2

    asyncio.run(initialize_twice_concurrently())
    asyncio.run(initialize_twice_concurrently())


def test_sync_mcp_cache_wait_stalls_an_event_loop_but_off_loop_wait_does_not() -> None:
    def blocking_factory() -> None:
        time.sleep(0.06)

    async def count_ticks_while(action) -> int:
        ticks = 0
        stop = asyncio.Event()

        async def heartbeat() -> None:
            nonlocal ticks
            while not stop.is_set():
                ticks += 1
                await asyncio.sleep(0.002)

        task = asyncio.create_task(heartbeat())
        await asyncio.sleep(0)
        await action()
        stop.set()
        await task
        return ticks

    async def same_loop_wait() -> None:
        blocking_factory()

    async def worker_thread_wait() -> None:
        await asyncio.to_thread(blocking_factory)

    blocked_ticks = asyncio.run(count_ticks_while(same_loop_wait))
    off_loop_ticks = asyncio.run(count_ticks_while(worker_thread_wait))

    assert blocked_ticks == 1
    assert off_loop_ticks > 1
