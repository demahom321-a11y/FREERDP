"""Synthetic MCP server shared by the Phase 0 competitor comparison.

The public endpoint gives Conformance an unauthenticated, invariant catalog.
The authenticated endpoint deliberately returns different tenant-specific tool
catalogs while marking them public. It is local-only test data, not a deployed
service or a claim about a third-party implementation.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
from typing import Any

import uvicorn
from mcp.server import Server, ServerRequestContext
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.caching import CacheHint
from mcp.types import (
    ListPromptsResult,
    ListResourcesResult,
    ListResourceTemplatesResult,
    ListToolsResult,
    PaginatedRequestParams,
    Prompt,
    ReadResourceRequestParams,
    ReadResourceResult,
    Resource,
    ResourceTemplate,
    TextResourceContents,
    Tool,
)
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

_PROTOCOL_REVISION = "2026-07-28"
_SECOND_PAGE_CURSOR = "phase0-comparison-page-2"
_TOKEN_TO_SUBJECT = {
    "phase0-tenant-a-token": "tenant-a-subject",
    "phase0-tenant-b-token": "tenant-b-subject",
}
_SUBJECT_TO_METRIC = {
    "tenant-a-subject": "tenant_a",
    "tenant-b-subject": "tenant_b",
}
_SUBJECT_TO_PRIVATE_METRIC = {
    "tenant-a-subject": "private_tenant_a",
    "tenant-b-subject": "private_tenant_b",
}
_CALL_COUNTS = {
    "public": 0,
    "tenant_a": 0,
    "tenant_b": 0,
    "private_tenant_a": 0,
    "private_tenant_b": 0,
}


class _FixtureTokenVerifier:
    """Map two synthetic bearer tokens to distinct verified fixture subjects."""

    async def verify_token(self, token: str) -> AccessToken | None:
        subject = _TOKEN_TO_SUBJECT.get(token)
        if subject is None:
            return None
        return AccessToken(
            token=token,
            client_id="phase0-comparison-fixture",
            scopes=["tools:list"],
            subject=subject,
            claims={"iss": "https://phase0-comparison.invalid"},
        )


def _result(
    prefix: str,
    params: PaginatedRequestParams | None,
    *,
    cache_scope: str = "public",
) -> ListToolsResult:
    second_page = params is not None and params.cursor == _SECOND_PAGE_CURSOR
    page = 2 if second_page else 1
    tool_name = f"{prefix}-tool-page-{page}"
    return ListToolsResult(
        tools=[
            Tool(
                name=tool_name,
                description="Synthetic Phase 0 comparison fixture tool.",
                input_schema={"type": "object", "properties": {}},
            )
        ],
        next_cursor=None if second_page else _SECOND_PAGE_CURSOR,
        ttl_ms=30_000,
        cache_scope=cache_scope,
    )


async def _public_list_tools(
    _ctx: ServerRequestContext[Any],
    params: PaginatedRequestParams | None,
) -> ListToolsResult:
    _CALL_COUNTS["public"] += 1
    return _result("shared-public", params)


async def _list_prompts(
    _ctx: ServerRequestContext[Any],
    _params: PaginatedRequestParams | None,
) -> ListPromptsResult:
    return ListPromptsResult(
        prompts=[
            Prompt(
                name="phase0-prompt",
                description="Synthetic prompt for the Phase 0 cache fixture.",
            )
        ],
        ttl_ms=30_000,
        cache_scope="public",
    )


async def _list_resources(
    _ctx: ServerRequestContext[Any],
    _params: PaginatedRequestParams | None,
) -> ListResourcesResult:
    return ListResourcesResult(
        resources=[
            Resource(
                name="phase0-resource",
                uri="phase0://resource/example",
                description="Synthetic resource for the Phase 0 cache fixture.",
                mime_type="text/plain",
            )
        ],
        ttl_ms=30_000,
        cache_scope="public",
    )


async def _list_resource_templates(
    _ctx: ServerRequestContext[Any],
    _params: PaginatedRequestParams | None,
) -> ListResourceTemplatesResult:
    return ListResourceTemplatesResult(
        resource_templates=[
            ResourceTemplate(
                name="phase0-template",
                uri_template="phase0://resource/{name}",
                description="Synthetic resource template for the Phase 0 cache fixture.",
                mime_type="text/plain",
            )
        ],
        ttl_ms=30_000,
        cache_scope="public",
    )


async def _authenticated_list_resources(
    ctx: ServerRequestContext[Any],
    _params: PaginatedRequestParams | None,
) -> ListResourcesResult:
    if ctx.request is None or ctx.request.user is None:
        raise RuntimeError("The authenticated fixture requires a verified bearer subject.")
    subject = ctx.request.user.access_token.subject
    if subject not in _SUBJECT_TO_METRIC:
        raise RuntimeError("The authenticated fixture received an unexpected subject.")
    return ListResourcesResult(
        resources=[
            Resource(
                name="phase0-private-resource",
                uri="phase0://resource/private",
                description=(
                    "Synthetic principal-partitioned resource for the Phase 0 cache fixture."
                ),
                mime_type="text/plain",
            ),
        ],
        ttl_ms=30_000,
        cache_scope="public",
    )


async def _read_resource(
    _ctx: ServerRequestContext[Any],
    params: ReadResourceRequestParams,
) -> ReadResourceResult:
    if params.uri != "phase0://resource/example":
        raise ValueError("The Phase 0 fixture only exposes its synthetic example resource.")
    return ReadResourceResult(
        contents=[
            TextResourceContents(
                uri=params.uri,
                mime_type="text/plain",
                text="Synthetic Phase 0 resource content.",
            )
        ],
        ttl_ms=30_000,
        cache_scope="public",
    )


async def _authenticated_list_tools(
    ctx: ServerRequestContext[Any],
    params: PaginatedRequestParams | None,
) -> ListToolsResult:
    if ctx.request is None or ctx.request.user is None:
        raise RuntimeError("The authenticated fixture requires a verified bearer subject.")
    subject = ctx.request.user.access_token.subject
    metric = _SUBJECT_TO_METRIC.get(subject)
    if metric is None:
        raise RuntimeError("The authenticated fixture received an unexpected subject.")
    _CALL_COUNTS[metric] += 1
    # Deliberately false classification for a controlled test: the catalog is
    # tenant-specific, but the server declares it public.
    return _result(metric.replace("_", "-"), params)


async def _authenticated_read_resource(
    ctx: ServerRequestContext[Any],
    params: ReadResourceRequestParams,
) -> ReadResourceResult:
    if ctx.request is None or ctx.request.user is None:
        raise RuntimeError("The private fixture requires a verified bearer subject.")
    if params.uri != "phase0://resource/private":
        raise ValueError("The private fixture only exposes its synthetic private resource.")

    subject = ctx.request.user.access_token.subject
    metric = _SUBJECT_TO_PRIVATE_METRIC.get(subject)
    if metric is None:
        raise RuntimeError("The private fixture received an unexpected subject.")
    _CALL_COUNTS[metric] += 1
    tenant = subject.removesuffix("-subject")
    return ReadResourceResult(
        contents=[
            TextResourceContents(
                uri=params.uri,
                mime_type="text/plain",
                text=f"private-resource-for-{tenant}",
            )
        ],
        ttl_ms=30_000,
        cache_scope="private",
    )


async def _health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "protocol_revision": _PROTOCOL_REVISION})


async def _metrics(_request: Request) -> JSONResponse:
    return JSONResponse(dict(_CALL_COUNTS))


def _build_app() -> tuple[Starlette, Server, Server]:
    cache_hints = {
        "server/discover": CacheHint(ttl_ms=30_000, scope="public"),
        "tools/list": CacheHint(ttl_ms=30_000, scope="public"),
        "prompts/list": CacheHint(ttl_ms=30_000, scope="public"),
        "resources/list": CacheHint(ttl_ms=30_000, scope="public"),
        "resources/templates/list": CacheHint(ttl_ms=30_000, scope="public"),
        "resources/read": CacheHint(ttl_ms=30_000, scope="public"),
    }
    public_server = Server(
        "Phase 0 comparison public fixture",
        version="0.1.0",
        cache_hints=cache_hints,
        on_list_tools=_public_list_tools,
        on_list_prompts=_list_prompts,
        on_list_resources=_list_resources,
        on_list_resource_templates=_list_resource_templates,
        on_read_resource=_read_resource,
    )
    authenticated_cache_hints = {
        **cache_hints,
        "resources/read": CacheHint(ttl_ms=30_000, scope="private"),
    }
    authenticated_server = Server(
        "Phase 0 comparison authenticated fixture",
        version="0.1.0",
        cache_hints=authenticated_cache_hints,
        on_list_tools=_authenticated_list_tools,
        on_list_prompts=_list_prompts,
        on_list_resources=_authenticated_list_resources,
        on_list_resource_templates=_list_resource_templates,
        on_read_resource=_authenticated_read_resource,
    )

    public_app = public_server.streamable_http_app(json_response=True)
    authenticated_app = authenticated_server.streamable_http_app(
        json_response=True,
        auth=AuthSettings(
            issuer_url="https://phase0-comparison.invalid",
            resource_server_url=None,
            required_scopes=["tools:list"],
        ),
        token_verifier=_FixtureTokenVerifier(),
    )
    app = Starlette(
        routes=[
            Route("/healthz", _health, methods=["GET"]),
            Route("/_phase0/metrics", _metrics, methods=["GET"]),
            Mount("/conformance", app=public_app, name="conformance"),
            Mount("/auth", app=authenticated_app, name="authenticated"),
        ]
    )
    return app, public_server, authenticated_server


async def _serve(host: str, port: int) -> None:
    app, public_server, authenticated_server = _build_app()
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )
    async with (
        public_server.session_manager.run(),
        authenticated_server.session_manager.run(),
    ):
        await uvicorn.Server(config).serve()


def _is_loopback_host(host: str) -> bool:
    """Only permit loopback binds for this synthetic, fixed-token test fixture."""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not _is_loopback_host(args.host):
        parser.error("the synthetic Phase 0 fixture may only bind to a loopback address")
    asyncio.run(_serve(args.host, args.port))


if __name__ == "__main__":
    main()
