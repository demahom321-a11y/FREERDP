"""Contract checks for the synthetic Phase 0 MCP comparison fixture."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from mcp.types import ReadResourceRequestParams

from experiments.competitor_comparison.server import (
    _authenticated_list_tools,
    _list_prompts,
    _list_resources,
    _list_resource_templates,
    _public_list_tools,
    _read_resource,
)


def test_all_sep2549_cacheable_fixture_handlers_return_valid_hints() -> None:
    async def exercise() -> None:
        tool_result = await _public_list_tools(None, None)
        prompts_result = await _list_prompts(None, None)
        resources_result = await _list_resources(None, None)
        templates_result = await _list_resource_templates(None, None)
        read_result = await _read_resource(
            None,
            ReadResourceRequestParams(uri="phase0://resource/example"),
        )

        for result in (
            tool_result,
            prompts_result,
            resources_result,
            templates_result,
            read_result,
        ):
            assert result.ttl_ms == 30_000
            assert result.cache_scope == "public"

        assert len(tool_result.tools) == 1
        assert len(prompts_result.prompts) == 1
        assert len(resources_result.resources) == 1
        assert len(templates_result.resource_templates) == 1
        assert read_result.contents[0].uri == "phase0://resource/example"
        assert read_result.contents[0].text == "Synthetic Phase 0 resource content."

    asyncio.run(exercise())


def test_authenticated_fixture_returns_principal_specific_catalogs_marked_public() -> None:
    async def exercise() -> None:
        def context(subject: str) -> Any:
            return SimpleNamespace(
                request=SimpleNamespace(
                    user=SimpleNamespace(
                        access_token=SimpleNamespace(subject=subject),
                    )
                )
            )

        tenant_a = await _authenticated_list_tools(
            context("tenant-a-subject"),
            None,
        )
        tenant_b = await _authenticated_list_tools(
            context("tenant-b-subject"),
            None,
        )

        assert tenant_a.tools[0].name == "tenant-a-tool-page-1"
        assert tenant_b.tools[0].name == "tenant-b-tool-page-1"
        assert tenant_a.tools[0].name != tenant_b.tools[0].name
        assert tenant_a.cache_scope == tenant_b.cache_scope == "public"
        assert tenant_a.ttl_ms == tenant_b.ttl_ms == 30_000

    asyncio.run(exercise())


def test_authenticated_fixture_requires_a_verified_subject() -> None:
    async def exercise() -> None:
        missing_user = SimpleNamespace(request=SimpleNamespace(user=None))
        unknown_user = SimpleNamespace(
            request=SimpleNamespace(
                user=SimpleNamespace(
                    access_token=SimpleNamespace(subject="unmapped-subject"),
                )
            )
        )

        for ctx in (missing_user, unknown_user):
            try:
                await _authenticated_list_tools(ctx, None)
            except RuntimeError:
                continue
            raise AssertionError("An absent or unrecognized principal was accepted.")

    asyncio.run(exercise())
