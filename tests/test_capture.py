import json  # noqa: I001
from pathlib import Path

import pytest

from mcp_release_check.capture import build_inspector_snapshot, write_snapshot
from mcp_release_check.cli import main
from mcp_release_check.loader import load_snapshot


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "inspector"


def build_snapshot(tools_name="tools-list.json", **overrides):
    args = {
        "tools_path": FIXTURES / tools_name,
        "server_info_path": FIXTURES / "initialize.json",
        "server_identity": "fixture://search-server",
        "transport": "stdio",
        "client_version": "0.20.0",
        "authorization_profile": "fixture-public",
        "client_capabilities": {},
        "authorization_fingerprint": "sha256:fixture-profile",
        "protocol_era": "modern",
    }
    args.update(overrides)
    return build_inspector_snapshot(**args)


def test_importer_converts_inspector_envelopes_to_valid_snapshot():
    document, warnings = build_snapshot()

    assert warnings == []
    assert document["context"]["server_identity"] == "fixture://search-server"
    assert document["context"]["server_version"] == "1.2.3"
    assert document["context"]["server_capabilities"] == {"tools": {}}
    assert document["context"]["server_instructions"] == "Read-only fixture server."
    assert document["context"]["capture"]["captured_at"] is None
    assert document["context"]["capture"]["imported_at"].endswith("Z")
    assert document["context"]["capture"]["provenance"]["collector_version"] == "0.20.0"
    assert document["context"]["protocol_version"] == "2026-07-28"
    assert document["context"]["client"]["name"] == "inspector-cli"
    assert document["context"]["capture"]["layer"] == "sdk"
    assert document["context"]["capture"]["catalog_complete"] is True
    assert document["context"]["capture"]["provenance"]["source"] == "mcp-inspector-cli"
    assert document["context"]["capture"]["provenance"]["tools_list_response"] == {
        "result_type": "complete",
        "cache_scope": "private",
        "ttl_ms": 0,
        "has_next_cursor": False,
    }
    assert "search" in {tool["name"] for tool in document["tools"]}


def test_importer_records_source_hashes_without_copying_raw_envelopes():
    document, _ = build_snapshot()
    artifacts = document["context"]["capture"]["provenance"]["artifacts"]

    assert len(artifacts["tools_list_sha256"]) == 64
    assert len(artifacts["server_info_sha256"]) == 64
    assert "Authorization" not in json.dumps(document)


def test_importer_marks_pagination_as_incomplete():
    document, warnings = build_snapshot("tools-list-paginated.json")

    assert document["context"]["capture"]["catalog_complete"] is False
    assert any("nextCursor" in warning for warning in warnings)


def test_importer_preserves_unknown_protocol_and_server_version_as_evidence_gaps():
    document, warnings = build_snapshot(
        server_version_override="unknown",
        protocol_version_override="future-protocol",
    )

    assert document["context"]["server_version"] == "unknown"
    assert document["context"]["protocol_version"] == "future-protocol"
    assert any("Server version" in warning for warning in warnings)
    assert any("Protocol version" in warning for warning in warnings)


def test_importer_rejects_identity_with_query_or_credentials():
    with pytest.raises(ValueError, match="must not contain credentials"):
        build_snapshot(server_identity="https://example.test/mcp?token=secret")


def test_importer_rejects_non_object_client_capabilities():
    with pytest.raises(ValueError, match="client.capabilities"):
        build_snapshot(client_capabilities=[])


def test_write_snapshot_refuses_to_replace_without_force(tmp_path):
    document, _ = build_snapshot()
    output = tmp_path / "baseline.snapshot.json"
    write_snapshot(document, output)

    with pytest.raises(FileExistsError, match="already exists"):
        write_snapshot(document, output)

    write_snapshot(document, output, overwrite=True)
    parsed = load_snapshot(output)
    assert parsed["context"]["server_version"] == "1.2.3"


def test_write_snapshot_creates_missing_parent_directories(tmp_path):
    document, _ = build_snapshot()
    output = tmp_path / "nested" / "captures" / "snapshot.json"

    write_snapshot(document, output)

    assert output.exists()
    assert load_snapshot(output)["tools"]["search"]["name"] == "search"


def test_import_inspector_cli_command_writes_a_snapshot(tmp_path, capsys):
    output = tmp_path / "captures" / "baseline.json"
    code = main(
        [
            "import-inspector",
            str(FIXTURES / "tools-list.json"),
            str(FIXTURES / "initialize.json"),
            "--server-identity",
            "fixture://search-server",
            "--transport",
            "stdio",
            "--client-version",
            "0.20.0",
            "--authorization-profile",
            "fixture-public",
            "--authorization-fingerprint",
            "sha256:fixture-profile",
            "--protocol-era",
            "modern",
            "--output",
            str(output),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "Imported 1 tool(s)" in captured.out
    assert "Client capabilities defaulted to an empty object" in captured.err
    assert output.exists()
    assert load_snapshot(output)["context"]["protocol_version"] == "2026-07-28"


def test_operator_capture_time_is_normalized_and_kept_separate_from_import_time():
    document, _ = build_snapshot(captured_at="2026-12-20T14:00:00+01:00")

    assert document["context"]["capture"]["captured_at"] == "2026-12-20T13:00:00Z"
    assert document["context"]["capture"]["imported_at"].endswith("Z")


def test_capture_time_requires_timezone():
    with pytest.raises(ValueError, match="must include a timezone offset"):
        build_snapshot(captured_at="2026-12-20T14:00:00")


def test_capture_time_rejects_malformed_iso_timestamp():
    with pytest.raises(ValueError, match="ISO 8601"):
        build_snapshot(captured_at="yesterday")


def test_importer_preserves_explicit_client_identity_name():
    document, _ = build_snapshot(client_name="custom-inspector-client")

    assert document["context"]["client"]["name"] == "custom-inspector-client"


def test_modern_tools_list_requires_result_type_cache_scope_and_ttl(tmp_path):
    source = json.loads((FIXTURES / "tools-list.json").read_text(encoding="utf-8"))
    source["result"].pop("ttlMs")
    tools_path = tmp_path / "modern-tools.json"
    tools_path.write_text(json.dumps(source), encoding="utf-8")

    with pytest.raises(ValueError, match="missing required response metadata: ttlMs"):
        build_snapshot(tools_path=tools_path)


def test_modern_tools_list_rejects_invalid_cache_scope(tmp_path):
    source = json.loads((FIXTURES / "tools-list.json").read_text(encoding="utf-8"))
    source["result"]["cacheScope"] = "shared"
    tools_path = tmp_path / "invalid-cache-scope.json"
    tools_path.write_text(json.dumps(source), encoding="utf-8")

    with pytest.raises(ValueError, match="cacheScope must be public or private"):
        build_snapshot(tools_path=tools_path)


def test_modern_tools_list_rejects_boolean_ttl(tmp_path):
    source = json.loads((FIXTURES / "tools-list.json").read_text(encoding="utf-8"))
    source["result"]["ttlMs"] = True
    tools_path = tmp_path / "invalid-ttl.json"
    tools_path.write_text(json.dumps(source), encoding="utf-8")

    with pytest.raises(ValueError, match="ttlMs must be a non-negative integer"):
        build_snapshot(tools_path=tools_path)


def test_legacy_tools_list_keeps_backward_compatibility_without_modern_cache_fields(
    tmp_path,
):
    source = json.loads((FIXTURES / "tools-list.json").read_text(encoding="utf-8"))
    for field in ("resultType", "cacheScope", "ttlMs"):
        source["result"].pop(field)
    tools_path = tmp_path / "legacy-tools.json"
    tools_path.write_text(json.dumps(source), encoding="utf-8")

    document, _ = build_snapshot(
        tools_path=tools_path,
        protocol_version_override="2025-11-25",
        protocol_era="legacy",
    )

    assert document["context"]["capture"]["catalog_complete"] is True
    assert document["context"]["capture"]["provenance"]["tools_list_response"] == {
        "result_type": None,
        "cache_scope": None,
        "ttl_ms": None,
        "has_next_cursor": False,
    }


def test_modern_inspector_projection_accepts_hashed_wire_metadata_sidecar(tmp_path):
    source = json.loads((FIXTURES / "tools-list.json").read_text(encoding="utf-8"))
    for field in ("resultType", "cacheScope", "ttlMs"):
        source["result"].pop(field)
    tools_path = tmp_path / "inspector-projected-tools.json"
    tools_path.write_text(json.dumps(source), encoding="utf-8")

    metadata = {
        "resultType": "complete",
        "cacheScope": "private",
        "ttlMs": 0,
        "nextCursor": None,
    }
    metadata_path = tmp_path / "tools-list-wire-metadata.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

    document, _ = build_snapshot(
        tools_path=tools_path,
        tools_list_metadata_path=metadata_path,
    )
    provenance = document["context"]["capture"]["provenance"]

    assert provenance["tools_list_response"] == {
        "result_type": "complete",
        "cache_scope": "private",
        "ttl_ms": 0,
        "has_next_cursor": False,
    }
    assert provenance["tools_list_metadata_source"] == "wire-sidecar"
    assert len(provenance["artifacts"]["tools_list_metadata_sha256"]) == 64


def test_modern_inspector_projection_requires_wire_metadata_sidecar(tmp_path):
    source = json.loads((FIXTURES / "tools-list.json").read_text(encoding="utf-8"))
    for field in ("resultType", "cacheScope", "ttlMs"):
        source["result"].pop(field)
    tools_path = tmp_path / "inspector-projected-tools.json"
    tools_path.write_text(json.dumps(source), encoding="utf-8")

    with pytest.raises(ValueError, match="supply --tools-list-metadata-json"):
        build_snapshot(tools_path=tools_path)


def test_wire_metadata_sidecar_rejects_conflicts_with_inspector_result(tmp_path):
    metadata_path = tmp_path / "conflicting-metadata.json"
    metadata_path.write_text(
        json.dumps(
            {
                "resultType": "complete",
                "cacheScope": "public",
                "ttlMs": 0,
                "nextCursor": None,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="cacheScope differs"):
        build_snapshot(tools_list_metadata_path=metadata_path)
