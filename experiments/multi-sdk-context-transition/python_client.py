"""Run the shared epoch-transition scenario through the official MCP Python SDK."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import os
from pathlib import Path
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


def parse_tool_json(result: Any) -> dict[str, Any]:
    for content in result.content:
        if content.type == "text":
            parsed = json.loads(content.text)
            if isinstance(parsed, dict):
                return parsed
    raise AssertionError("MCP tool result did not contain a JSON text object")


class StaleEpochResultError(RuntimeError):
    """Raised when a tool result belongs to an earlier authorization epoch."""


def recipient_epoch_guard(
    result: dict[str, Any], current_epoch: Any
) -> dict[str, Any]:
    """Prevent application use of a result stamped with an older epoch."""
    if result.get("issued_epoch") != current_epoch:
        raise StaleEpochResultError("tool result belongs to a stale authorization epoch")
    return result


async def request_json(
    http: httpx2.AsyncClient, method: str, url: str
) -> dict[str, Any]:
    response = await http.request(method, url)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise AssertionError("control endpoint did not return a JSON object")
    return payload


async def run(base_url: str, scenario_path: Path, output_path: Path) -> None:
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    async with httpx2.AsyncClient(timeout=10) as control:
        await request_json(control, "POST", f"{base_url}/control/reset")
        async with Client(
            streamable_http_client(f"{base_url}/mcp"),
            mode=scenario["protocol_revision"],
        ) as client:
            start = parse_tool_json(
                await client.call_tool(scenario["current_epoch_tool"], {})
            )
            if start["epoch"] != scenario["initial_epoch"]:
                raise AssertionError("fixture did not start at the expected epoch")

            stale_task = asyncio.create_task(
                client.call_tool(scenario["stale_tool"], {})
            )
            held = False
            for _ in range(100):
                snapshot = await request_json(
                    control, "GET", f"{base_url}/control/status"
                )
                if snapshot["held"]:
                    held = True
                    break
                await asyncio.sleep(0.05)
            if not held:
                raise TimeoutError("fixture did not receive the held tool call")

            changed = await request_json(
                control, "POST", f"{base_url}/control/transition"
            )
            if changed["epoch"] != scenario["transition_epoch"]:
                raise AssertionError("fixture transition epoch did not match scenario")

            stale = parse_tool_json(await stale_task)
            current = parse_tool_json(
                await client.call_tool(scenario["current_epoch_tool"], {})
            )
            try:
                recipient_epoch_guard(stale, current["epoch"])
            except StaleEpochResultError:
                stale_rejected = True
            else:
                raise AssertionError("stale result crossed the recipient epoch gate")

            fresh = parse_tool_json(
                await client.call_tool(scenario["fresh_tool"], {})
            )
            recipient_epoch_guard(fresh, current["epoch"])
            fresh_accepted = True

            evidence = {
                "status": "PASS",
                "client": "python",
                "scenario_id": scenario["scenario_id"],
                "sdk_version": importlib.metadata.version("mcp"),
                "sdk_commit": os.environ["MCPRC_PYTHON_SDK_COMMIT"],
                "protocol_revision": scenario["protocol_revision"],
                "initial_epoch": start["epoch"],
                "transition_epoch": current["epoch"],
                "stale_result_rejected": stale_rejected,
                "fresh_result_accepted": fresh_accepted,
                "transport": "streamable_http",
            }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(evidence, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument(
        "--scenario",
        type=Path,
        default=Path(__file__).with_name("scenario.json"),
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.base_url, args.scenario, args.output))


if __name__ == "__main__":
    main()
