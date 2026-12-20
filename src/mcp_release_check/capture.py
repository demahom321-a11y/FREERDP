"""Safe import of saved MCP Inspector CLI JSON envelopes.

This module never starts a process, opens a socket, or invokes an MCP tool. It turns
two user-supplied Inspector outputs (initialize + tools/list) into a versioned snapshot.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mcp_release_check.loader import (
    KNOWN_PROTOCOL_VERSIONS,
    MAX_TOOLS,
    _read_json,
    _require_mapping,
    _require_text,
    parse_snapshot,
)


def _unwrap_result(value: Any, label: str) -> dict[str, Any]:
    current = _require_mapping(value, label)
    for _ in range(3):
        nested = current.get("result")
        if not isinstance(nested, dict):
            break
        current = nested
    return current


def _safe_identity(value: str) -> str:
    identity = _require_text(value, "server_identity").strip()
    parsed = urlsplit(identity)
    if parsed.scheme in {"http", "https"} and (
        parsed.username or parsed.password or parsed.query or parsed.fragment
    ):
        raise ValueError(
            "server_identity must not contain credentials, query parameters, or fragments"
        )
    return identity



MAX_TOOLS_LIST_PAGES = 128
MAX_CAPTURE_BUNDLE_BYTES = 8 * 1024 * 1024
TOOLS_LIST_PAGES_FORMAT = "mcp-release-check.tools-list-pages"


def _bundle_member_path(base_directory: Path, value: Any, label: str) -> Path:
    """Resolve a bundle path without allowing absolute paths or directory escape."""
    relative = Path(_require_text(value, label))
    if relative.is_absolute():
        raise ValueError(f"{label} must be relative to the manifest directory")
    try:
        resolved = (base_directory / relative).resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"{label} does not identify a readable bundle file") from exc
    try:
        resolved.relative_to(base_directory)
    except ValueError as exc:
        raise ValueError(f"{label} resolves outside the manifest directory") from exc
    if not resolved.is_file():
        raise ValueError(f"{label} must identify a regular file")
    return resolved


def build_tools_list_pages_snapshot(
    *,
    pages_manifest_path: str | Path,
    server_info_path: str | Path,
    server_identity: str,
    transport: str,
    client_version: str,
    authorization_profile: str,
    client_name: str = "wire-capture-client",
    client_capabilities: dict[str, Any] | None = None,
    authorization_fingerprint: str | None = None,
    server_version_override: str | None = None,
    protocol_version_override: str | None = None,
    collector_version: str = "operator-supplied",
    protocol_era: str = "auto",
    captured_at: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Import a complete, locally saved tools/list JSON-RPC pagination chain.

    The manifest and all request/response files are read locally. This function
    never follows cursors, opens a connection, or invokes an MCP method.
    """
    manifest_path = Path(pages_manifest_path).resolve(strict=True)
    manifest_value, manifest_raw = _read_json(manifest_path)
    manifest = _require_mapping(manifest_value, "tools/list pages manifest")
    if manifest.get("format") != TOOLS_LIST_PAGES_FORMAT:
        raise ValueError(
            f"tools/list pages manifest format must be {TOOLS_LIST_PAGES_FORMAT!r}"
        )
    if manifest.get("schema_version") != 1:
        raise ValueError("tools/list pages manifest schema_version must be 1")
    if set(manifest) != {"format", "schema_version", "pages"}:
        raise ValueError("tools/list pages manifest contains unsupported fields")

    page_entries = manifest.get("pages")
    if not isinstance(page_entries, list) or not page_entries:
        raise ValueError("tools/list pages manifest must contain a non-empty pages array")
    if len(page_entries) > MAX_TOOLS_LIST_PAGES:
        raise ValueError(
            f"tools/list pages manifest exceeds the page limit of {MAX_TOOLS_LIST_PAGES}"
        )

    base_directory = manifest_path.parent
    info_path = Path(server_info_path).resolve(strict=True)
    if not info_path.is_file():
        raise ValueError("server_info_path must identify a regular file")
    total_bytes = manifest_path.stat().st_size + info_path.stat().st_size
    if total_bytes > MAX_CAPTURE_BUNDLE_BYTES:
        raise ValueError(
            f"capture bundle exceeds the aggregate limit of {MAX_CAPTURE_BUNDLE_BYTES} bytes"
        )

    seen_paths: set[Path] = set()
    seen_request_ids: set[str | int] = set()
    requested_cursors: set[str] = set()
    returned_cursors: set[str] = set()
    aggregate_tools: list[dict[str, Any]] = []
    tool_names: set[str] = set()
    page_evidence: list[dict[str, Any]] = []
    page_files: list[tuple[Path, Path, bytes, bytes]] = []
    previous_next_cursor: str | None = None
    common_result_type: str | None = None
    common_cache_scope: str | None = None
    ttl_values: list[int] = []

    for index, entry_value in enumerate(page_entries):
        label = f"tools/list pages manifest.pages[{index}]"
        entry = _require_mapping(entry_value, label)
        if set(entry) != {"request", "response"}:
            raise ValueError(f"{label} must contain exactly request and response paths")

        request_path = _bundle_member_path(
            base_directory, entry.get("request"), f"{label}.request"
        )
        response_path = _bundle_member_path(
            base_directory, entry.get("response"), f"{label}.response"
        )
        for member in (request_path, response_path):
            if member in seen_paths:
                raise ValueError("a capture bundle file must not be reused across pages")
            seen_paths.add(member)
            total_bytes += member.stat().st_size
        if total_bytes > MAX_CAPTURE_BUNDLE_BYTES:
            raise ValueError(
                f"capture bundle exceeds the aggregate limit of {MAX_CAPTURE_BUNDLE_BYTES} bytes"
            )

        request_value, request_raw = _read_json(request_path)
        response_value, response_raw = _read_json(response_path)
        request = _require_mapping(request_value, f"page {index + 1} JSON-RPC request")
        response = _require_mapping(response_value, f"page {index + 1} JSON-RPC response")

        if request.get("jsonrpc") != "2.0" or request.get("method") != "tools/list":
            raise ValueError(
                f"page {index + 1} request must be a JSON-RPC 2.0 tools/list request"
            )
        if response.get("jsonrpc") != "2.0":
            raise ValueError(f"page {index + 1} response must be a JSON-RPC 2.0 response")

        request_id = request.get("id")
        response_id = response.get("id")
        valid_id = (
            (isinstance(request_id, str) and bool(request_id.strip()))
            or (isinstance(request_id, int) and not isinstance(request_id, bool))
        )
        if not valid_id:
            raise ValueError(
                f"page {index + 1} request id must be a non-empty string or integer"
            )
        if type(response_id) is not type(request_id) or response_id != request_id:
            raise ValueError(f"page {index + 1} response id does not match its request id")
        if request_id in seen_request_ids:
            raise ValueError("JSON-RPC request ids must be unique within the page bundle")
        seen_request_ids.add(request_id)

        params = request.get("params")
        if not isinstance(params, dict):
            raise ValueError(f"page {index + 1} tools/list request params must be an object")
        request_cursor = params.get("cursor")
        if "cursor" in params and not isinstance(request_cursor, str):
            raise ValueError(f"page {index + 1} request cursor must be a string when present")

        if index == 0:
            if "cursor" in params:
                raise ValueError("the first tools/list request must not contain a cursor")
        else:
            if "cursor" not in params or request_cursor != previous_next_cursor:
                raise ValueError(
                    f"page {index + 1} request cursor does not match "
                    "the previous response nextCursor"
                )
            if request_cursor in requested_cursors:
                raise ValueError("tools/list request cursor cycle detected")
            requested_cursors.add(request_cursor)

        result = _require_mapping(
            response.get("result"), f"page {index + 1} JSON-RPC response result"
        )
        tools_value = result.get("tools")
        if not isinstance(tools_value, list):
            raise ValueError(f"page {index + 1} tools/list result must contain a tools array")

        result_type = result.get("resultType")
        cache_scope = result.get("cacheScope")
        ttl_ms = result.get("ttlMs")
        if result_type is not None and (
            not isinstance(result_type, str) or not result_type.strip()
        ):
            raise ValueError(f"page {index + 1} resultType must be a non-empty string")
        if cache_scope is not None and cache_scope not in {"public", "private"}:
            raise ValueError(f"page {index + 1} cacheScope must be public or private")
        if ttl_ms is not None and (
            isinstance(ttl_ms, bool) or not isinstance(ttl_ms, int) or ttl_ms < 0
        ):
            raise ValueError(f"page {index + 1} ttlMs must be a non-negative integer")

        next_cursor = result.get("nextCursor")
        if "nextCursor" in result and not isinstance(next_cursor, str):
            raise ValueError(f"page {index + 1} nextCursor must be a string when present")
        has_next_cursor = "nextCursor" in result

        if index == 0:
            common_result_type = result_type
            common_cache_scope = cache_scope
        elif result_type != common_result_type or cache_scope != common_cache_scope:
            raise ValueError(
                "resultType and cacheScope must remain consistent across tools/list pages"
            )

        if ttl_ms is not None:
            ttl_values.append(ttl_ms)

        for tool_index, tool_value in enumerate(tools_value):
            tool = _require_mapping(tool_value, f"page {index + 1} tools[{tool_index}]")
            name = _require_text(
                tool.get("name"), f"page {index + 1} tools[{tool_index}].name"
            )
            if name in tool_names:
                raise ValueError(f"duplicate tool name across tools/list pages: {name!r}")
            tool_names.add(name)
            aggregate_tools.append(tool)
            if len(aggregate_tools) > MAX_TOOLS:
                raise ValueError(f"tools/list pages exceed the tool limit of {MAX_TOOLS}")

        if has_next_cursor:
            if next_cursor in returned_cursors or next_cursor in requested_cursors:
                raise ValueError("tools/list cursor cycle detected")
            returned_cursors.add(next_cursor)
        if index < len(page_entries) - 1 and not has_next_cursor:
            raise ValueError(
                f"page {index + 1} has no nextCursor but the manifest contains another page"
            )
        if index == len(page_entries) - 1 and has_next_cursor:
            raise ValueError(
                "the final manifest page still has nextCursor; the catalog is incomplete"
            )
        previous_next_cursor = next_cursor if has_next_cursor else None

        tools_canonical = json.dumps(
            tools_value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        page_files.append((request_path, response_path, request_raw, response_raw))
        page_evidence.append(
            {
                "page": index + 1,
                "tools_count": len(tools_value),
                "result_type": result_type,
                "cache_scope": cache_scope,
                "ttl_ms": ttl_ms,
                "has_next_cursor": has_next_cursor,
                "request_sha256": hashlib.sha256(request_raw).hexdigest(),
                "response_sha256": hashlib.sha256(response_raw).hexdigest(),
                "tools_sha256": hashlib.sha256(tools_canonical).hexdigest(),
            }
        )

    info_value, _ = _read_json(info_path)
    info_result = _unwrap_result(info_value, "server-info capture")
    protocol_version = (
        protocol_version_override
        or info_result.get("protocolVersion")
        or info_result.get("protocol_version")
        or "unknown"
    )
    if protocol_version == "2026-07-28":
        for page_number, evidence in enumerate(page_evidence, start=1):
            missing = [
                name
                for name, value in (
                    ("resultType", evidence["result_type"]),
                    ("cacheScope", evidence["cache_scope"]),
                    ("ttlMs", evidence["ttl_ms"]),
                )
                if value is None
            ]
            if missing:
                raise ValueError(
                    f"page {page_number} is missing required MCP 2026-07-28 "
                    f"tools/list metadata: {', '.join(missing)}"
                )

    document, warnings = build_inspector_snapshot(
        tools_path=page_files[0][1],
        server_info_path=info_path,
        server_identity=server_identity,
        transport=transport,
        client_version=client_version,
        authorization_profile=authorization_profile,
        client_name=client_name,
        client_capabilities=client_capabilities,
        authorization_fingerprint=authorization_fingerprint,
        server_version_override=server_version_override,
        protocol_version_override=protocol_version_override,
        inspector_version=collector_version,
        protocol_era=protocol_era,
        captured_at=captured_at,
    )

    provenance = document["context"]["capture"]["provenance"]
    artifacts = provenance["artifacts"]
    artifacts.pop("tools_list_sha256", None)
    artifacts.pop("tools_list_metadata_sha256", None)
    artifacts["tools_list_manifest_sha256"] = hashlib.sha256(manifest_raw).hexdigest()
    artifacts["tools_list_page_artifacts"] = [
        {
            "page": index + 1,
            "request_sha256": hashlib.sha256(request_raw).hexdigest(),
            "response_sha256": hashlib.sha256(response_raw).hexdigest(),
        }
        for index, (_, _, request_raw, response_raw) in enumerate(page_files)
    ]

    document["tools"] = aggregate_tools
    document["context"]["capture"]["layer"] = "wire"
    document["context"]["capture"]["catalog_complete"] = True
    provenance["source"] = "mcp-tools-list-wire-pages"
    provenance["tools_list_metadata_source"] = "wire-pages-manifest"
    provenance["tools_list_response"] = {
        "result_type": common_result_type,
        "cache_scope": common_cache_scope,
        "ttl_ms": min(ttl_values) if ttl_values else None,
        "has_next_cursor": False,
        "page_count": len(page_evidence),
        "pages": page_evidence,
    }

    warnings = [warning for warning in warnings if "nextCursor" not in warning]
    parse_snapshot(document, source="multi-page tools/list wire import")
    return document, warnings


def build_inspector_snapshot(
    *,
    tools_path: str | Path,
    server_info_path: str | Path,
    server_identity: str,
    tools_list_metadata_path: str | Path | None = None,
    transport: str,
    client_version: str,
    authorization_profile: str,
    client_name: str = "inspector-cli",
    client_capabilities: dict[str, Any] | None = None,
    authorization_fingerprint: str | None = None,
    server_version_override: str | None = None,
    protocol_version_override: str | None = None,
    inspector_version: str | None = None,
    protocol_era: str = "auto",
    captured_at: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Build and validate a snapshot from saved Inspector JSON output files."""
    if transport not in {"stdio", "http"}:
        raise ValueError("transport must be stdio or http")
    if protocol_era not in {"legacy", "modern", "auto"}:
        raise ValueError("protocol_era must be legacy, modern, or auto")

    tools_value, tools_raw = _read_json(Path(tools_path))
    info_value, info_raw = _read_json(Path(server_info_path))
    tools_result = _unwrap_result(tools_value, "tools-list capture")
    info_result = _unwrap_result(info_value, "server-info capture")

    tools_metadata_result: dict[str, Any] = {}
    tools_metadata_raw: bytes | None = None
    if tools_list_metadata_path is not None:
        metadata_value, tools_metadata_raw = _read_json(Path(tools_list_metadata_path))
        tools_metadata_result = _unwrap_result(metadata_value, "raw tools-list response metadata")

    def response_field(name: str) -> Any:
        cli_has_value = name in tools_result
        wire_has_value = name in tools_metadata_result
        cli_value = tools_result.get(name)
        wire_value = tools_metadata_result.get(name)
        if cli_has_value and wire_has_value and cli_value != wire_value:
            raise ValueError(
                f"tools-list {name} differs between Inspector output and wire metadata"
            )
        if cli_has_value:
            return cli_value
        if wire_has_value:
            return wire_value
        return None

    tools = tools_result.get("tools")
    if not isinstance(tools, list):
        raise ValueError(
            "tools-list capture must contain result.tools as an array; "
            "use Inspector --method tools/list --format json"
        )

    next_cursor = response_field("nextCursor")
    if next_cursor is not None and not isinstance(next_cursor, str):
        raise ValueError("tools-list nextCursor must be a string when present")
    has_more_pages = isinstance(next_cursor, str)

    result_type = response_field("resultType")
    cache_scope = response_field("cacheScope")
    ttl_ms = response_field("ttlMs")
    if result_type is not None and (not isinstance(result_type, str) or not result_type.strip()):
        raise ValueError("tools-list resultType must be a non-empty string")
    if cache_scope is not None and cache_scope not in {"public", "private"}:
        raise ValueError("tools-list cacheScope must be public or private")
    if ttl_ms is not None and (
        isinstance(ttl_ms, bool) or not isinstance(ttl_ms, int) or ttl_ms < 0
    ):
        raise ValueError("tools-list ttlMs must be a non-negative integer")

    tools_list_response = {
        "result_type": result_type,
        "cache_scope": cache_scope,
        "ttl_ms": ttl_ms,
        "has_next_cursor": has_more_pages,
    }

    server_info = info_result.get("serverInfo")
    if not isinstance(server_info, dict):
        server_info = info_result.get("server_info")
    if not isinstance(server_info, dict):
        server_info = {}

    server_version = server_version_override or server_info.get("version") or "unknown"
    protocol_version = (
        protocol_version_override
        or info_result.get("protocolVersion")
        or info_result.get("protocol_version")
        or "unknown"
    )
    is_modern_protocol = protocol_version == "2026-07-28"
    if is_modern_protocol:
        missing_fields = [
            field
            for field, value in (
                ("resultType", result_type),
                ("cacheScope", cache_scope),
                ("ttlMs", ttl_ms),
            )
            if value is None
        ]
        if missing_fields:
            joined = ", ".join(missing_fields)
            raise ValueError(
                "MCP 2026-07-28 tools/list capture is missing required response "
                f"metadata: {joined}. MCP Inspector CLI projects tools/list to a "
                "tools-only object; supply --tools-list-metadata-json with the "
                "unmodified result object captured from the matching JSON-RPC response."
            )

    server_name = server_info.get("name")
    if server_name is not None and not isinstance(server_name, str):
        server_name = None

    capabilities = info_result.get("capabilities")
    if not isinstance(capabilities, dict):
        capabilities = {}
    server_instructions = info_result.get("instructions")
    if server_instructions is not None and not isinstance(server_instructions, str):
        server_instructions = None

    auth_profile = _require_text(authorization_profile, "authorization_profile")
    client_version = _require_text(client_version, "client_version")
    client_name = _require_text(client_name, "client_name")
    collector_version = _require_text(inspector_version or client_version, "inspector_version")
    if authorization_fingerprint is not None:
        authorization_fingerprint = _require_text(
            authorization_fingerprint, "authorization_fingerprint"
        )

    warnings: list[str] = []
    if not isinstance(info_result.get("capabilities"), dict):
        warnings.append(
            "Server capabilities were absent from the Inspector initialize output; "
            "non-tool capability changes cannot be assessed."
        )
    if server_version == "unknown":
        warnings.append(
            "Server version was not present in the Inspector initialize output; "
            "release attribution will be INDETERMINATE unless --server-version is supplied."
        )
    try:
        parsed_protocol_date = date.fromisoformat(str(protocol_version))
        protocol_is_known = (
            parsed_protocol_date.isoformat() == str(protocol_version)
            and str(protocol_version) in KNOWN_PROTOCOL_VERSIONS
        )
    except ValueError:
        protocol_is_known = False
    if not protocol_is_known:
        warnings.append(
            "Protocol version is absent, malformed, or unsupported by this analyzer release; "
            "comparability will be INDETERMINATE unless --protocol-version supplies "
            "a supported revision."
        )
    if has_more_pages:
        warnings.append(
            "Inspector tools/list output contains nextCursor. Only the captured page was "
            "imported and catalog_complete is false; fetch every page before claiming "
            "a complete catalog."
        )
    if client_capabilities is None:
        client_capabilities = {}
        warnings.append(
            "Client capabilities defaulted to an empty object. Confirm this matches the "
            "Inspector client configuration before relying on context comparability."
        )

    normalized_capture_time = None
    if captured_at is not None:
        try:
            parsed_capture_time = datetime.fromisoformat(
                _require_text(captured_at, "captured_at").replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError(
                "captured_at must be an ISO 8601 timestamp with an explicit timezone"
            ) from exc
        if parsed_capture_time.tzinfo is None:
            raise ValueError(
                "captured_at must include a timezone offset; "
                "naive local timestamps are not accepted"
            )
        normalized_capture_time = (
            parsed_capture_time.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        )
    imported_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    document = {
        "schema_version": 1,
        "context": {
            "server_identity": _safe_identity(server_identity),
            "server_name": server_name,
            "server_capabilities": capabilities,
            "server_instructions": server_instructions,
            "server_version": _require_text(str(server_version), "server_version"),
            "protocol_version": _require_text(str(protocol_version), "protocol_version"),
            "client": {
                "name": client_name,
                "version": client_version,
                "capabilities": client_capabilities,
            },
            "transport": transport,
            "authorization": {
                "profile_id": auth_profile,
                "fingerprint": authorization_fingerprint,
            },
            "capture": {
                "layer": "sdk",
                "catalog_complete": not has_more_pages,
                "captured_at": normalized_capture_time,
                "imported_at": imported_at,
                "provenance": {
                    "source": "mcp-inspector-cli",
                    "collector_version": collector_version,
                    "requested_protocol_era": protocol_era,
                    "tools_list_response": tools_list_response,
                    "tools_list_metadata_source": (
                        "wire-sidecar" if tools_metadata_raw is not None else "inspector-output"
                    ),
                    "artifacts": {
                        "tools_list_sha256": hashlib.sha256(tools_raw).hexdigest(),
                        "server_info_sha256": hashlib.sha256(info_raw).hexdigest(),
                        **(
                            {
                                "tools_list_metadata_sha256": hashlib.sha256(
                                    tools_metadata_raw
                                ).hexdigest()
                            }
                            if tools_metadata_raw is not None
                            else {}
                        ),
                    },
                },
            },
        },
        "tools": tools,
    }

    # Validate exactly the object that will be written, using the same rules as compare.
    parse_snapshot(document, source="Inspector import")
    return document, warnings


def write_snapshot(
    document: dict[str, Any], output_path: str | Path, *, overwrite: bool = False
) -> Path:
    """Write a snapshot atomically; refuse accidental replacement by default."""
    destination = Path(output_path)
    if destination.exists() and not overwrite:
        raise FileExistsError(
            f"{destination} already exists; choose another path or pass --force to replace it"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if overwrite:
            os.replace(temporary_name, destination)
        else:
            # Linking is atomic and fails if another writer created the path meanwhile.
            os.link(temporary_name, destination)
            os.unlink(temporary_name)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return destination
