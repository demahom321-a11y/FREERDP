"""Strict, bounded, offline loaders for snapshots and consumer profiles."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_NESTING_DEPTH = 64
MAX_SCHEMA_NODES = 10_000
MAX_TOOLS = 5_000
MAX_REQUIRED_TOOLS = 5_000
MAX_INPUT_EXAMPLES = 5_000
KNOWN_PROTOCOL_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28"}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def _check_depth(value: Any) -> None:
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_NESTING_DEPTH:
            raise ValueError(f"JSON nesting exceeds the limit of {MAX_NESTING_DEPTH}")
        if isinstance(current, dict):
            stack.extend((item, depth + 1) for item in current.values())
        elif isinstance(current, list):
            stack.extend((item, depth + 1) for item in current)


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not valid JSON")


def _parse_finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError(f"non-finite JSON number {value!r} is not supported")
    return parsed


def _read_json(path: Path) -> tuple[Any, bytes]:
    raw = path.read_bytes()
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"{path}: document exceeds {MAX_DOCUMENT_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: input must be UTF-8") from exc
    try:
        value = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
            parse_float=_parse_finite_float,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    _check_depth(value)
    return value, raw


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


_SINGLE_SCHEMA_KEYWORDS = {
    "additionalItems",
    "additionalProperties",
    "contains",
    "contentSchema",
    "else",
    "if",
    "items",
    "not",
    "propertyNames",
    "then",
    "unevaluatedItems",
    "unevaluatedProperties",
}
_ARRAY_SCHEMA_KEYWORDS = {"allOf", "anyOf", "oneOf", "prefixItems"}
_MAP_SCHEMA_KEYWORDS = {
    "$defs",
    "definitions",
    "dependentSchemas",
    "patternProperties",
    "properties",
}


def _schema_nodes(root: dict[str, Any], label: str) -> list[dict[str, Any]]:
    """Walk only JSON Schema positions, not arbitrary instance data such as const/examples."""
    nodes: list[dict[str, Any]] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if len(nodes) >= MAX_SCHEMA_NODES:
            raise ValueError(
                f"{label}: JSON Schema exceeds the node limit of {MAX_SCHEMA_NODES}"
            )
        nodes.append(node)
        for keyword in _SINGLE_SCHEMA_KEYWORDS:
            child = node.get(keyword)
            if isinstance(child, dict):
                stack.append(child)
            elif keyword == "items" and isinstance(child, list):
                stack.extend(item for item in child if isinstance(item, dict))
        for keyword in _ARRAY_SCHEMA_KEYWORDS:
            children = node.get(keyword)
            if isinstance(children, list):
                stack.extend(item for item in children if isinstance(item, dict))
        for keyword in _MAP_SCHEMA_KEYWORDS:
            children = node.get(keyword)
            if isinstance(children, dict):
                stack.extend(item for item in children.values() if isinstance(item, dict))
        dependencies = node.get("dependencies")
        if isinstance(dependencies, dict):
            stack.extend(item for item in dependencies.values() if isinstance(item, dict))
    return nodes


def _resolve_local_reference(
    nodes: list[dict[str, Any]], reference: str, label: str, keyword: str
) -> None:
    try:
        fragment = unquote(reference[1:], errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label}: malformed local {keyword} fragment") from exc
    if not fragment:
        return

    if fragment.startswith("/"):
        current: Any = nodes[0]
        for raw_segment in fragment[1:].split("/"):
            index = 0
            while index < len(raw_segment):
                if raw_segment[index] == "~" and (
                    index + 1 >= len(raw_segment) or raw_segment[index + 1] not in "01"
                ):
                    raise ValueError(f"{label}: malformed JSON Pointer in local {keyword}")
                index += 2 if raw_segment[index] == "~" else 1
            segment = raw_segment.replace("~1", "/").replace("~0", "~")
            if isinstance(current, dict) and segment in current:
                current = current[segment]
            elif isinstance(current, list) and segment.isdigit() and int(segment) < len(current):
                current = current[int(segment)]
            else:
                raise ValueError(f"{label}: local {keyword} {reference!r} does not resolve")
        return

    if any(fragment in {node.get("$anchor"), node.get("$dynamicAnchor")} for node in nodes):
        return
    raise ValueError(f"{label}: local {keyword} {reference!r} does not resolve")


def _check_local_references(schema: dict[str, Any], label: str) -> None:
    nodes = _schema_nodes(schema, label)
    for node in nodes:
        for keyword in ("$ref", "$dynamicRef"):
            reference = node.get(keyword)
            if reference is None:
                continue
            if not isinstance(reference, str) or not reference.startswith("#"):
                raise ValueError(
                    f"{label}: external {keyword} values are disabled; "
                    "use a self-contained schema with local references"
                )
            _resolve_local_reference(nodes, reference, label, keyword)


def _validate_schema(schema: Any, label: str) -> None:
    if not isinstance(schema, dict):
        raise ValueError(f"{label} must be a JSON Schema object")
    _check_local_references(schema, label)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        location = "/".join(str(part) for part in exc.absolute_path)
        suffix = f" at {location}" if location else ""
        raise ValueError(
            f"{label} is not valid JSON Schema 2020-12{suffix}: {exc.message}"
        ) from exc


def parse_snapshot(
    value: Any, raw: bytes | None = None, source: str = "snapshot"
) -> dict[str, Any]:
    document = _require_mapping(value, source)
    if document.get("schema_version") != 1:
        raise ValueError(f"{source}: schema_version must be 1")

    context = _require_mapping(document.get("context"), f"{source}.context")
    _require_text(context.get("server_identity"), f"{source}.context.server_identity")
    _require_text(context.get("server_version"), f"{source}.context.server_version")

    protocol_version = _require_text(
        context.get("protocol_version"), f"{source}.context.protocol_version"
    )
    try:
        parsed_date = date.fromisoformat(protocol_version)
        protocol_version_valid = parsed_date.isoformat() == protocol_version
    except ValueError:
        protocol_version_valid = False

    client = _require_mapping(context.get("client"), f"{source}.context.client")
    _require_text(client.get("name"), f"{source}.context.client.name")
    _require_text(client.get("version"), f"{source}.context.client.version")
    _require_mapping(client.get("capabilities"), f"{source}.context.client.capabilities")
    _require_text(context.get("transport"), f"{source}.context.transport")

    authorization = _require_mapping(
        context.get("authorization"), f"{source}.context.authorization"
    )
    _require_text(authorization.get("profile_id"), f"{source}.context.authorization.profile_id")
    fingerprint = authorization.get("fingerprint")
    if fingerprint is not None and (not isinstance(fingerprint, str) or not fingerprint.strip()):
        raise ValueError(
            f"{source}.context.authorization.fingerprint must be a non-empty string or null"
        )

    capture = _require_mapping(context.get("capture"), f"{source}.context.capture")
    if capture.get("layer") not in {"wire", "sdk", "manual"}:
        raise ValueError(f"{source}.context.capture.layer must be wire, sdk, or manual")
    if not isinstance(capture.get("catalog_complete"), bool):
        raise ValueError(f"{source}.context.capture.catalog_complete must be a boolean")

    tools_value = document.get("tools")
    if not isinstance(tools_value, list):
        raise ValueError(f"{source}.tools must be an array")
    if len(tools_value) > MAX_TOOLS:
        raise ValueError(f"{source}.tools exceeds the tool limit of {MAX_TOOLS}")

    tools: dict[str, dict[str, Any]] = {}
    for index, tool_value in enumerate(tools_value):
        tool = _require_mapping(tool_value, f"{source}.tools[{index}]")
        name = _require_text(tool.get("name"), f"{source}.tools[{index}].name")
        if name in tools:
            raise ValueError(f"{source}: duplicate tool name {name!r}")
        _validate_schema(tool.get("inputSchema"), f"{source}.tools[{index}].inputSchema")
        if "outputSchema" in tool and tool["outputSchema"] is not None:
            _validate_schema(tool["outputSchema"], f"{source}.tools[{index}].outputSchema")
        tools[name] = tool

    canonical = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    digest = hashlib.sha256(raw if raw is not None else canonical).hexdigest()
    return {
        "schema_version": 1,
        "context": context,
        "tools": tools,
        "digest": digest,
        "source": source,
        "protocol_known": protocol_version_valid and protocol_version in KNOWN_PROTOCOL_VERSIONS,
        "protocol_version_valid": protocol_version_valid,
    }


def load_snapshot(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    value, raw = _read_json(source)
    return parse_snapshot(value, raw=raw, source=str(source))


def load_consumer_profile(path: str | Path | None) -> dict[str, Any]:
    if path is None:
        return {
            "consumer": "unspecified",
            "required_tools": [],
            "required_tools_complete": False,
            "input_examples": [],
            "input_examples_complete": False,
        }

    source = Path(path)
    value, _ = _read_json(source)
    profile = _require_mapping(value, str(source))
    consumer = _require_text(profile.get("consumer", "unnamed-consumer"), "consumer")
    required_tools = profile.get("required_tools", [])
    examples = profile.get("input_examples", [])
    if not isinstance(required_tools, list) or not all(
        isinstance(item, str) and item.strip() for item in required_tools
    ):
        raise ValueError(f"{source}.required_tools must be an array of non-empty strings")
    if len(required_tools) > MAX_REQUIRED_TOOLS:
        raise ValueError(
            f"{source}.required_tools exceeds the limit of {MAX_REQUIRED_TOOLS}"
        )
    if len(set(required_tools)) != len(required_tools):
        raise ValueError(f"{source}.required_tools must not contain duplicates")
    if not isinstance(examples, list):
        raise ValueError(f"{source}.input_examples must be an array")
    if len(examples) > MAX_INPUT_EXAMPLES:
        raise ValueError(
            f"{source}.input_examples exceeds the limit of {MAX_INPUT_EXAMPLES}"
        )

    normalized_examples: list[dict[str, Any]] = []
    for index, example_value in enumerate(examples):
        example = _require_mapping(example_value, f"{source}.input_examples[{index}]")
        tool = _require_text(example.get("tool"), f"{source}.input_examples[{index}].tool")
        if "input" not in example:
            raise ValueError(f"{source}.input_examples[{index}].input is required")
        normalized_examples.append(
            {
                "id": str(example.get("id", index + 1)),
                "tool": tool,
                "input": example["input"],
            }
        )

    for field in ("required_tools_complete", "input_examples_complete"):
        if field in profile and not isinstance(profile[field], bool):
            raise ValueError(f"{source}.{field} must be a boolean")

    return {
        "consumer": consumer,
        "required_tools": required_tools,
        "required_tools_complete": profile.get("required_tools_complete", False),
        "input_examples": normalized_examples,
        "input_examples_complete": profile.get("input_examples_complete", False),
    }
