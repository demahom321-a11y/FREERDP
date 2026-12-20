import json  # noqa: I001
from pathlib import Path

import pytest

from mcp_release_check.capture import (
    build_inspector_snapshot,
    build_tools_list_pages_snapshot,
    write_snapshot,
)
from mcp_release_check.cli import main
from mcp_release_check.loader import load_snapshot


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "inspector"
PAGES_FIXTURES = FIXTURES / "pages"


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


def build_pages_snapshot(manifest_name="manifest.json", **overrides):
    args = {
        "pages_manifest_path": PAGES_FIXTURES / manifest_name,
        "server_info_path": FIXTURES / "initialize.json",
        "server_identity": "fixture://search-server",
        "transport": "stdio",
        "client_version": "0.20.0",
        "client_name": "wire-capture-client",
        "authorization_profile": "fixture-public",
        "client_capabilities": {},
        "authorization_fingerprint": "sha256:fixture-profile",
        "protocol_era": "modern",
        "collector_version": "fixture-collector/1.0",
    }
    args.update(overrides)
    return build_tools_list_pages_snapshot(**args)


def test_multi_page_wire_import_builds_complete_catalog_and_retains_page_evidence():
    document, warnings = build_pages_snapshot()

    assert warnings == []
    assert document["context"]["capture"]["layer"] == "wire"
    assert document["context"]["capture"]["catalog_complete"] is True
    assert {tool["name"] for tool in document["tools"]} == {"search", "lookup"}
    provenance = document["context"]["capture"]["provenance"]
    assert provenance["source"] == "mcp-tools-list-wire-pages"
    response = provenance["tools_list_response"]
    assert response["page_count"] == 2
    assert response["ttl_ms"] == 120000
    assert response["has_next_cursor"] is False
    assert [item["tools_count"] for item in response["pages"]] == [1, 1]
    assert all(len(item["response_sha256"]) == 64 for item in response["pages"])
    assert "opaque-cursor-page-2" not in json.dumps(document)
    assert len(provenance["artifacts"]["tools_list_manifest_sha256"]) == 64


def test_multi_page_wire_import_is_accepted_by_published_snapshot_schema():
    from jsonschema import Draft202012Validator

    document, _ = build_pages_snapshot()
    schema = json.loads((ROOT / "schemas" / "snapshot.schema.json").read_text(encoding="utf-8"))

    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(document)


def test_multi_page_wire_import_rejects_cursor_chain_mismatch(tmp_path):
    source_dir = PAGES_FIXTURES
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest["pages"][1]["request"] = "page-002-request-wrong-cursor.json"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in (
        "page-001-request.json",
        "page-001-response.json",
        "page-002-response.json",
    ):
        (tmp_path / name).write_bytes((source_dir / name).read_bytes())
    wrong_request = json.loads((source_dir / "page-002-request.json").read_text(encoding="utf-8"))
    wrong_request["params"]["cursor"] = "not-the-returned-cursor"
    (tmp_path / "page-002-request-wrong-cursor.json").write_text(
        json.dumps(wrong_request), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="does not match the previous response"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_multi_page_wire_import_rejects_response_id_mismatch(tmp_path):
    source_dir = PAGES_FIXTURES
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in (
        "page-001-request.json",
        "page-002-request.json",
        "page-001-response.json",
        "page-002-response.json",
    ):
        (tmp_path / name).write_bytes((source_dir / name).read_bytes())
    response = json.loads((tmp_path / "page-002-response.json").read_text(encoding="utf-8"))
    response["id"] = 999
    (tmp_path / "page-002-response.json").write_text(json.dumps(response), encoding="utf-8")

    with pytest.raises(ValueError, match="does not match its request id"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_multi_page_wire_import_rejects_duplicate_tools_across_pages(tmp_path):
    source_dir = PAGES_FIXTURES
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in (
        "page-001-request.json",
        "page-002-request.json",
        "page-001-response.json",
        "page-002-response.json",
    ):
        (tmp_path / name).write_bytes((source_dir / name).read_bytes())
    first = json.loads((tmp_path / "page-001-response.json").read_text(encoding="utf-8"))
    second = json.loads((tmp_path / "page-002-response.json").read_text(encoding="utf-8"))
    second["result"]["tools"] = first["result"]["tools"]
    (tmp_path / "page-002-response.json").write_text(json.dumps(second), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate tool name across"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_multi_page_wire_import_rejects_manifest_that_ends_with_next_cursor(tmp_path):
    source_dir = PAGES_FIXTURES
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest["pages"] = manifest["pages"][:1]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in ("page-001-request.json", "page-001-response.json"):
        (tmp_path / name).write_bytes((source_dir / name).read_bytes())

    with pytest.raises(ValueError, match="final manifest page still has nextCursor"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_multi_page_wire_import_rejects_path_escape(tmp_path):
    manifest = {
        "format": "mcp-release-check.tools-list-pages",
        "schema_version": 1,
        "pages": [{"request": "../initialize.json", "response": "page.json"}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="must be relative|outside the manifest"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_multi_page_wire_import_rejects_symlink_escape(tmp_path):
    source_dir = PAGES_FIXTURES
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    outside_request = tmp_path / "outside-request.json"
    outside_request.write_text(
        json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        ),
        encoding="utf-8",
    )
    request_link = bundle_dir / "request-link.json"
    try:
        request_link.symlink_to(outside_request)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not available in this environment")

    (bundle_dir / "page-001-response.json").write_bytes(
        (source_dir / "page-001-response.json").read_bytes()
    )
    manifest = {
        "format": "mcp-release-check.tools-list-pages",
        "schema_version": 1,
        "pages": [
            {"request": "request-link.json", "response": "page-001-response.json"}
        ],
    }
    manifest_path = bundle_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="resolves outside the manifest directory"):
        build_pages_snapshot(pages_manifest_path=manifest_path)


def test_multi_page_wire_import_rejects_cursor_loop(tmp_path):
    source_dir = PAGES_FIXTURES
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in (
        "page-001-request.json",
        "page-002-request.json",
        "page-001-response.json",
        "page-002-response.json",
    ):
        (tmp_path / name).write_bytes((source_dir / name).read_bytes())
    response = json.loads((tmp_path / "page-002-response.json").read_text(encoding="utf-8"))
    response["result"]["nextCursor"] = "opaque-cursor-page-2"
    (tmp_path / "page-002-response.json").write_text(json.dumps(response), encoding="utf-8")

    with pytest.raises(ValueError, match="cursor cycle"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_multi_page_wire_import_rejects_inconsistent_cache_scope(tmp_path):
    source_dir = PAGES_FIXTURES
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in (
        "page-001-request.json",
        "page-002-request.json",
        "page-001-response.json",
        "page-002-response.json",
    ):
        (tmp_path / name).write_bytes((source_dir / name).read_bytes())
    response = json.loads((tmp_path / "page-002-response.json").read_text(encoding="utf-8"))
    response["result"]["cacheScope"] = "public"
    (tmp_path / "page-002-response.json").write_text(json.dumps(response), encoding="utf-8")

    with pytest.raises(ValueError, match="must remain consistent"):
        build_pages_snapshot(pages_manifest_path=tmp_path / "manifest.json")


def test_import_tools_list_pages_cli_command_writes_complete_snapshot(tmp_path, capsys):
    output = tmp_path / "captures" / "complete.json"
    code = main(
        [
            "import-tools-list-pages",
            str(PAGES_FIXTURES / "manifest.json"),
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
            "--collector-version",
            "fixture-collector/1.0",
            "--protocol-era",
            "modern",
            "--output",
            str(output),
        ]
    )
    captured = capsys.readouterr()

    assert code == 0
    assert "Imported 2 tool(s) from 2 tools/list page(s)" in captured.out
    assert "Catalog complete: yes" in captured.out
    assert load_snapshot(output)["context"]["capture"]["catalog_complete"] is True
