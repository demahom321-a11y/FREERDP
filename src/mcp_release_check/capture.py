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
        tools_metadata_result = _unwrap_result(
            metadata_value, "raw tools-list response metadata"
        )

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
    has_more_pages = isinstance(next_cursor, str) and bool(next_cursor.strip())

    result_type = response_field("resultType")
    cache_scope = response_field("cacheScope")
    ttl_ms = response_field("ttlMs")
    if result_type is not None and (
        not isinstance(result_type, str) or not result_type.strip()
    ):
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
