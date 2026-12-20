import pytest

from mcp_release_check.loader import parse_snapshot


def valid_document():
    return {
        "schema_version": 1,
        "context": {
            "server_identity": "fixture://server",
            "server_version": "1.0.0",
            "protocol_version": "2026-07-28",
            "client": {"name": "test-client", "version": "1.0", "capabilities": {}},
            "transport": "stdio",
            "authorization": {"profile_id": "test", "fingerprint": "sha256:test"},
            "capture": {"layer": "wire", "catalog_complete": True},
        },
        "tools": [
            {
                "name": "hello",
                "inputSchema": {"type": "object", "properties": {}},
            }
        ],
    }


def test_valid_snapshot_is_normalized():
    result = parse_snapshot(valid_document())
    assert result["protocol_known"] is True
    assert "hello" in result["tools"]
    assert len(result["digest"]) == 64


def test_unknown_protocol_is_preserved_but_marked_unknown():
    document = valid_document()
    document["context"]["protocol_version"] = "2026-09-01"
    result = parse_snapshot(document)
    assert result["protocol_known"] is False


def test_external_schema_reference_is_rejected():
    document = valid_document()
    document["tools"][0]["inputSchema"]["$ref"] = "https://example.invalid/schema.json"
    with pytest.raises(ValueError, match="external"):
        parse_snapshot(document)


def test_invalid_json_schema_is_rejected():
    document = valid_document()
    document["tools"][0]["inputSchema"] = {"type": "not-a-json-schema-type"}
    with pytest.raises(ValueError, match="not valid JSON Schema"):
        parse_snapshot(document)


def test_duplicate_tool_names_are_rejected():
    document = valid_document()
    document["tools"].append(document["tools"][0])
    with pytest.raises(ValueError, match="duplicate tool name"):
        parse_snapshot(document)


def test_invalid_protocol_revision_is_preserved_as_unknown_evidence():
    document = valid_document()
    document["context"]["protocol_version"] = "not-a-protocol-date"
    result = parse_snapshot(document)
    assert result["protocol_version_valid"] is False
    assert result["protocol_known"] is False


def test_unknown_server_build_is_preserved_for_indeterminate_comparison():
    document = valid_document()
    document["context"]["server_version"] = "unknown"
    result = parse_snapshot(document)
    assert result["context"]["server_version"] == "unknown"


def test_local_schema_reference_must_resolve():
    document = valid_document()
    document["tools"][0]["inputSchema"]["properties"] = {"query": {"$ref": "#/$defs/missing"}}
    with pytest.raises(ValueError, match="does not resolve"):
        parse_snapshot(document)


def test_valid_local_schema_reference_is_supported():
    document = valid_document()
    document["tools"][0]["inputSchema"] = {
        "$defs": {"query": {"type": "string"}},
        "type": "object",
        "properties": {"query": {"$ref": "#/$defs/query"}},
    }
    result = parse_snapshot(document)
    assert "hello" in result["tools"]


def test_external_ref_like_value_inside_const_is_instance_data():
    document = valid_document()
    document["tools"][0]["inputSchema"]["const"] = {
        "$ref": "https://example.invalid/is-instance-data"
    }
    result = parse_snapshot(document)
    assert "hello" in result["tools"]


def test_non_standard_json_constant_is_rejected(tmp_path):
    from mcp_release_check.loader import load_snapshot

    path = tmp_path / "nonstandard.json"
    path.write_text('{"value": NaN}', encoding="utf-8")
    with pytest.raises(ValueError, match="non-standard JSON constant"):
        load_snapshot(path)


def test_extreme_json_number_is_rejected(tmp_path):
    from mcp_release_check.loader import load_snapshot

    path = tmp_path / "overflow.json"
    path.write_text('{"value": 1e999}', encoding="utf-8")
    with pytest.raises(ValueError, match="non-finite JSON number"):
        load_snapshot(path)


def test_snapshot_rejects_tool_catalog_over_limit():
    from mcp_release_check.loader import MAX_TOOLS

    document = valid_document()
    document["tools"] = [{}] * (MAX_TOOLS + 1)

    with pytest.raises(ValueError, match="tool limit"):
        parse_snapshot(document)


def test_schema_node_walker_has_a_hard_limit():
    from mcp_release_check.loader import MAX_SCHEMA_NODES

    document = valid_document()
    document["tools"][0]["inputSchema"] = {
        "type": "object",
        "properties": {
            f"field_{index}": {"type": "string"} for index in range(MAX_SCHEMA_NODES + 1)
        },
    }

    with pytest.raises(ValueError, match="node limit"):
        parse_snapshot(document)


def test_consumer_profile_rejects_too_many_input_examples(tmp_path):
    import json

    from mcp_release_check.loader import MAX_INPUT_EXAMPLES, load_consumer_profile

    path = tmp_path / "consumer.json"
    profile = {
        "consumer": "test-client",
        "input_examples": [
            {"tool": "search", "input": {"query": "x"}}
            for _ in range(MAX_INPUT_EXAMPLES + 1)
        ],
    }
    path.write_text(json.dumps(profile), encoding="utf-8")

    with pytest.raises(ValueError, match="input_examples exceeds"):
        load_consumer_profile(path)


def test_consumer_profile_rejects_too_many_required_tools(tmp_path):
    import json

    from mcp_release_check.loader import MAX_REQUIRED_TOOLS, load_consumer_profile

    path = tmp_path / "consumer.json"
    profile = {
        "consumer": "test-client",
        "required_tools": [f"tool_{index}" for index in range(MAX_REQUIRED_TOOLS + 1)],
    }
    path.write_text(json.dumps(profile), encoding="utf-8")

    with pytest.raises(ValueError, match="required_tools exceeds"):
        load_consumer_profile(path)
