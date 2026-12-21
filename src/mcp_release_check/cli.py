"""Command-line entry point."""

from __future__ import annotations  # noqa: I001

import argparse
import json
import sys
from pathlib import Path

from mcp_release_check.capture import (
    build_inspector_snapshot,
    build_tools_list_pages_snapshot,
    write_snapshot,
)
from mcp_release_check.engine import compare_snapshots
from mcp_release_check.loader import load_consumer_profile, load_snapshot
from mcp_release_check.reporting import render_json, render_sarif, render_text
from mcp_release_check.transitions import (
    evaluate_context_transition_run,
    load_context_transition_run,
    render_context_transition_json,
    render_context_transition_text,
)



def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-release-check",
        description="Evidence-aware compatibility analysis for saved MCP contract snapshots.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    compare = subparsers.add_parser("compare", help="compare baseline and candidate snapshots")
    compare.add_argument("baseline", type=Path, help="baseline snapshot JSON")
    compare.add_argument("candidate", type=Path, help="candidate snapshot JSON")
    compare.add_argument(
        "--consumer-profile",
        type=Path,
        help="optional consumer dependency and input-example profile JSON",
    )
    compare.add_argument(
        "--format",
        choices=("text", "json", "sarif"),
        default="text",
        help="report format (default: text)",
    )
    compare.add_argument("--output", type=Path, help="write the report to this file")

    importer = subparsers.add_parser(
        "import-inspector",
        help="import saved MCP Inspector CLI initialize and tools/list JSON outputs",
    )
    importer.add_argument(
        "tools_list",
        type=Path,
        help="saved Inspector tools/list --format json output",
    )
    importer.add_argument(
        "server_info",
        type=Path,
        help="saved Inspector initialize --format json output",
    )
    importer.add_argument(
        "--server-identity",
        required=True,
        help="stable identity without URL credentials or query strings",
    )
    importer.add_argument("--transport", required=True, choices=("stdio", "http"))
    importer.add_argument(
        "--tools-list-metadata-json",
        type=Path,
        help=(
            "raw tools/list result metadata JSON sidecar; required for modern MCP "
            "when the Inspector CLI projection omits resultType/cacheScope/ttlMs"
        ),
    )
    importer.add_argument(
        "--client-version",
        required=True,
        help="exact MCP client version used for capture",
    )
    importer.add_argument(
        "--client-name",
        default="inspector-cli",
        help="client identity name advertised during protocol discovery",
    )
    importer.add_argument(
        "--client-capabilities-json",
        help="JSON object describing the client capabilities used for capture",
    )
    importer.add_argument(
        "--authorization-profile",
        required=True,
        help="user-defined authorization context label",
    )
    importer.add_argument(
        "--authorization-fingerprint",
        help="optional stable, non-secret fingerprint of that authorization context",
    )
    importer.add_argument(
        "--server-version",
        help="override serverInfo.version when identified elsewhere",
    )
    importer.add_argument(
        "--protocol-version",
        help="override protocolVersion from initialize output",
    )
    importer.add_argument(
        "--inspector-version",
        help="collector version; defaults to --client-version",
    )
    importer.add_argument(
        "--captured-at",
        help="optional ISO 8601 capture timestamp with timezone; separate from import time",
    )
    importer.add_argument(
        "--protocol-era",
        choices=("legacy", "modern", "auto"),
        default="auto",
    )
    importer.add_argument("--output", type=Path, required=True, help="destination snapshot path")
    importer.add_argument(
        "--force", action="store_true", help="replace an existing destination snapshot"
    )

    pages_importer = subparsers.add_parser(
        "import-tools-list-pages",
        help="import a complete, locally saved tools/list JSON-RPC page chain",
    )
    pages_importer.add_argument("manifest", type=Path)
    pages_importer.add_argument("server_info", type=Path)
    pages_importer.add_argument("--server-identity", required=True)
    pages_importer.add_argument("--transport", required=True, choices=("stdio", "http"))
    pages_importer.add_argument("--client-version", required=True)
    pages_importer.add_argument("--client-name", default="wire-capture-client")
    pages_importer.add_argument("--client-capabilities-json")
    pages_importer.add_argument("--authorization-profile", required=True)
    pages_importer.add_argument("--authorization-fingerprint")
    pages_importer.add_argument("--server-version")
    pages_importer.add_argument("--protocol-version")
    pages_importer.add_argument("--collector-version", default="operator-supplied")
    pages_importer.add_argument("--captured-at")
    pages_importer.add_argument(
        "--protocol-era", choices=("legacy", "modern", "auto"), default="auto"
    )
    pages_importer.add_argument("--output", type=Path, required=True)
    pages_importer.add_argument("--force", action="store_true")

    transition = subparsers.add_parser(
        "verify-context-transition",
        help="verify a saved SDK context-transition evidence bundle",
    )
    transition.add_argument("bundle", type=Path, help="saved context-transition run JSON")
    transition.add_argument(
        "--source-root",
        type=Path,
        help="optional root used to recompute the SDK-source and harness SHA-256 values",
    )
    transition.add_argument(
        "--format", choices=("text", "json"), default="text", help="report format"
    )
    transition.add_argument("--output", type=Path, help="write the report to this file")

    return parser


def _import_tools_list_pages(args: argparse.Namespace) -> int:
    capabilities = None
    if args.client_capabilities_json is not None:
        capabilities = json.loads(args.client_capabilities_json)
        if not isinstance(capabilities, dict):
            raise ValueError("--client-capabilities-json must decode to a JSON object")

    document, warnings = build_tools_list_pages_snapshot(
        pages_manifest_path=args.manifest,
        server_info_path=args.server_info,
        server_identity=args.server_identity,
        transport=args.transport,
        client_version=args.client_version,
        client_name=args.client_name,
        authorization_profile=args.authorization_profile,
        client_capabilities=capabilities,
        authorization_fingerprint=args.authorization_fingerprint,
        server_version_override=args.server_version,
        protocol_version_override=args.protocol_version,
        collector_version=args.collector_version,
        protocol_era=args.protocol_era,
        captured_at=args.captured_at,
    )
    destination = write_snapshot(document, args.output, overwrite=args.force)
    page_count = document["context"]["capture"]["provenance"]["tools_list_response"]["page_count"]
    print(f"Imported {len(document['tools'])} tool(s) from {page_count} tools/list page(s).")
    print(f"Snapshot: {destination}")
    print("Catalog complete: yes")
    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    return 0


def _import_inspector(args: argparse.Namespace) -> int:
    capabilities = None
    if args.client_capabilities_json is not None:
        capabilities = json.loads(args.client_capabilities_json)
        if not isinstance(capabilities, dict):
            raise ValueError("--client-capabilities-json must decode to a JSON object")

    document, warnings = build_inspector_snapshot(
        tools_path=args.tools_list,
        server_info_path=args.server_info,
        server_identity=args.server_identity,
        tools_list_metadata_path=args.tools_list_metadata_json,
        transport=args.transport,
        client_version=args.client_version,
        client_name=args.client_name,
        authorization_profile=args.authorization_profile,
        client_capabilities=capabilities,
        authorization_fingerprint=args.authorization_fingerprint,
        server_version_override=args.server_version,
        protocol_version_override=args.protocol_version,
        inspector_version=args.inspector_version,
        protocol_era=args.protocol_era,
        captured_at=args.captured_at,
    )
    destination = write_snapshot(document, args.output, overwrite=args.force)
    complete = document["context"]["capture"]["catalog_complete"]
    print(f"Imported {len(document['tools'])} tool(s) from MCP Inspector.")
    print(f"Snapshot: {destination}")
    print(f"Catalog complete: {'yes' if complete else 'no'}")
    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "import-inspector":
            return _import_inspector(args)
        if args.command == "import-tools-list-pages":
            return _import_tools_list_pages(args)

        if args.command == "verify-context-transition":
            bundle = load_context_transition_run(args.bundle)
            report = evaluate_context_transition_run(bundle, source_root=args.source_root)
            output = (
                render_context_transition_json(report)
                if args.format == "json"
                else render_context_transition_text(report)
            )
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(output + "\n", encoding="utf-8")
            else:
                print(output)
            return {
                "NO_VIOLATION_OBSERVED": 0,
                "OBSERVED_VIOLATION": 1,
                "INDETERMINATE": 2,
            }[report["status"]]

        baseline = load_snapshot(args.baseline)
        candidate = load_snapshot(args.candidate)
        profile = load_consumer_profile(args.consumer_profile)
        report = compare_snapshots(baseline, candidate, profile)
    except (OSError, ValueError) as exc:
        print(f"mcp-release-check: {exc}", file=sys.stderr)
        return 2

    renderers = {"text": render_text, "json": render_json, "sarif": render_sarif}
    output = renderers[args.format](report)
    if args.output:
        try:
            args.output.write_text(output + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"mcp-release-check: cannot write report: {exc}", file=sys.stderr)
            return 2
    else:
        print(output)

    return {"NO_BREAK_FOUND": 0, "BREAKING": 1, "INDETERMINATE": 2}[report.status]
