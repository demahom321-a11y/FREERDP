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
