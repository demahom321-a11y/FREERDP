"""Deterministic text, JSON, and SARIF report renderers."""

from __future__ import annotations

import json
from typing import Any

from mcp_release_check.engine import ComparisonReport


def render_json(report: ComparisonReport) -> str:
    return json.dumps(report.to_dict(), indent=2, sort_keys=True, ensure_ascii=False)


def render_text(report: ComparisonReport) -> str:
    lines = [
        f"MCP Release Check: {report.status}",
        f"Comparable captures: {'yes' if report.comparable else 'no'}",
        f"Findings: {len(report.findings)}",
        (f"Baseline: {report.baseline_digest[:12]}  Candidate: {report.candidate_digest[:12]}"),
    ]
    if report.blockers:
        lines.append("Comparability blockers:")
        lines.extend(f"  - {item}" for item in report.blockers)
    if report.findings:
        lines.append("Findings:")
        for finding in report.findings:
            tool = f" [{finding.tool}]" if finding.tool else ""
            lines.append(f"  {finding.level.upper():7} {finding.rule_id}{tool}: {finding.message}")
    else:
        lines.append("No contract changes or findings were detected in the analyzed scope.")
    if report.next_evidence:
        lines.append("Next evidence to collect:")
        for request in report.next_evidence:
            lines.append(f"  - [{request['trigger']}] {request['action']}")
    if report.notes:
        lines.append("Scope notes:")
        lines.extend(f"  - {item}" for item in report.notes)
    return "\n".join(lines)


def render_sarif(report: ComparisonReport) -> str:
    rules: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    level_map = {"error": "error", "warning": "warning", "note": "note"}
    for finding in report.findings:
        rules.setdefault(
            finding.rule_id,
            {
                "id": finding.rule_id,
                "shortDescription": {"text": finding.rule_id},
                "defaultConfiguration": {"level": level_map.get(finding.level, "note")},
            },
        )
        results.append(
            {
                "ruleId": finding.rule_id,
                "level": level_map.get(finding.level, "note"),
                "message": {"text": finding.message},
                "properties": {
                    "tool": finding.tool,
                    "evidence": finding.evidence,
                },
            }
        )
    payload = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "MCP Release Check",
                        "informationUri": "https://github.com/demahom321-a11y/mcp-tool-contract",
                        "rules": list(rules.values()),
                    }
                },
                "results": results,
                "properties": {
                    "releaseCheckStatus": report.status,
                    "comparable": report.comparable,
                    "blockers": report.blockers,
                    "nextEvidence": report.next_evidence,
                },
            }
        ],
    }
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
