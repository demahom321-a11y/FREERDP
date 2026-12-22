"""Deterministic, local-only MCP fixture for official-client transition probes."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

STATE: dict[str, Any] = {
    "epoch": 1,
    "held": False,
    "release_event": asyncio.Event(),
}
SERVER = MCPServer("MCPContextTransitionFixture")


@SERVER.tool()
async def context_epoch() -> str:
    """Return the fixture's current monotonic policy epoch."""
    return json.dumps({"epoch": STATE["epoch"]}, separators=(",", ":"))


@SERVER.tool()
async def held_result() -> str:
    """Return an epoch-stamped result after the control endpoint releases it."""
    captured_epoch = STATE["epoch"]
    release_event: asyncio.Event = STATE["release_event"]
    STATE["held"] = True
    await release_event.wait()
    return json.dumps(
        {"issued_epoch": captured_epoch, "value": "held-result"},
        separators=(",", ":"),
    )


@SERVER.tool()
async def fresh_result() -> str:
    """Return a result stamped with the current fixture epoch."""
    return json.dumps(
        {"issued_epoch": STATE["epoch"], "value": "fresh-result"},
        separators=(",", ":"),
    )


async def health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def status(_request: Request) -> JSONResponse:
    return JSONResponse({"epoch": STATE["epoch"], "held": STATE["held"]})


async def reset(_request: Request) -> JSONResponse:
    STATE["epoch"] = 1
    STATE["held"] = False
    STATE["release_event"] = asyncio.Event()
    return JSONResponse({"epoch": STATE["epoch"], "reset": True})


async def transition(_request: Request) -> JSONResponse:
    STATE["epoch"] += 1
    STATE["release_event"].set()
    return JSONResponse({"epoch": STATE["epoch"], "transitioned": True})


@asynccontextmanager
async def lifespan(_app: Starlette) -> AsyncIterator[None]:
    async with SERVER.session_manager.run():
        yield


def build_app(port: int) -> Starlette:
    allowed_host = f"127.0.0.1:{port}"
    mcp_app = SERVER.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=[allowed_host]),
    )
    return Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/control/status", status, methods=["GET"]),
            Route("/control/reset", reset, methods=["POST"]),
            Route("/control/transition", transition, methods=["POST"]),
            Mount("/", app=mcp_app),
        ],
        lifespan=lifespan,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run(build_app(args.port), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
