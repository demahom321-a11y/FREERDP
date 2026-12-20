"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mcp_release_check.engine import compare_snapshots
from mcp_release_check.loader import load_consumer_profile, load_snapshot
from mcp_release_check.reporting import render_json, render_sarif, render_text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-release-check",
        description=(
            "Compare MCP release snapshots without executing tools "
            "or contacting servers."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    compare = subparsers.add_parser(
        "compare", help="compare baseline and candidate snapshots"
    )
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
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
