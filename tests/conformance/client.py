from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Mapping
from typing import Any

from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from mcp_release_check.client_adapter import ContextFencedMCPClient, OperationEffect
from mcp_release_check.context_fence import ContextBinding, ContextEpochFence

EXPECTED_PROTOCOL = "2026-07-28"
EXPECTED_SCENARIO = "tools_call"


def _context_binding(protocol: str) -> ContextBinding:
    # These are deliberately synthetic, non-secret test fingerprints.
    return ContextBinding(
        authorization_context_fingerprint="a" * 64,
        server_identity_fingerprint="b" * 64,
        protocol_revision=protocol,
        tool_catalog_fingerprint="c" * 64,
    )


async def _run(server_url: str, scenario: str, protocol: str) -> dict[str, Any]:
    if scenario != EXPECTED_SCENARIO:
        raise ValueError(f"Unsupported conformance scenario: {scenario!r}")
    if protocol != EXPECTED_PROTOCOL:
        raise ValueError(
            f"Expected protocol {EXPECTED_PROTOCOL!r}, received {protocol!r}"
        )

    # Validate that the context is JSON data without persisting or printing it.
    raw_context = os.environ.get("MCP_CONFORMANCE_CONTEXT", "{}")
    context = json.loads(raw_context)
    if not isinstance(context, Mapping):
        raise ValueError("MCP_CONFORMANCE_CONTEXT must decode to an object")

    fence = ContextEpochFence(_context_binding(protocol))
    transport = streamable_http_client(server_url)
    raw_client = Client(
        transport,
        mode=protocol,
        validate_tool_results=False,
    )

    async with ContextFencedMCPClient(raw_client, fence) as client:
        listing = await client.list_tools(operation_id="conformance:tools-list")
        tool_names = [tool.name for tool in listing.tools]
        if "add_numbers" not in tool_names:
            raise RuntimeError("Conformance fixture did not expose add_numbers")

        result = await client.call_tool(
            "add_numbers",
            {"a": 2, "b": 3},
            effect=OperationEffect.READ_ONLY,
            operation_id="conformance:tools-call:add-numbers",
        )

        texts = [
            item.text
            for item in (getattr(result, "content", None) or [])
            if isinstance(getattr(item, "text", None), str)
        ]
        if bool(getattr(result, "isError", False)):
            raise RuntimeError("Conformance fixture returned an MCP tool error")
        if not any("5" in value for value in texts):
            raise RuntimeError("Conformance fixture did not return the expected sum")

    return {
        "scenario": scenario,
        "protocol_revision": protocol,
        "adapter": "ContextFencedMCPClient",
        "tool": "add_numbers",
        "arguments": {"a": 2, "b": 3},
        "text_result_observed": True,
        "context_fingerprints": "synthetic",
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("Conformance server URL argument is required", file=sys.stderr)
        return 2

    server_url = sys.argv[-1]
    scenario = os.environ.get("MCP_CONFORMANCE_SCENARIO", "")
    protocol = os.environ.get("MCP_CONFORMANCE_PROTOCOL_VERSION", "")

    try:
        evidence = asyncio.run(_run(server_url, scenario, protocol))
    except Exception as exc:
        # Never echo the scenario context, headers, tokens, or request metadata.
        print(f"Conformance client failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(evidence, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
