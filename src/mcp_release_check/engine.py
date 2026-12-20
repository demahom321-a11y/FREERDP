"""Deterministic, evidence-aware comparison engine."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError


@dataclass
class Finding:
    rule_id: str
    level: str
    message: str
    tool: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class ComparisonReport:
    status: str
    comparable: bool
    baseline_digest: str
    candidate_digest: str
    blockers: list[str]
    findings: list[Finding]
    summary: dict[str, int]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": "MCP Release Check",
            "report_version": 1,
            "status": self.status,
            "comparable": self.comparable,
            "baseline_digest": self.baseline_digest,
            "candidate_digest": self.candidate_digest,
            "blockers": self.blockers,
            "summary": self.summary,
            "findings": [asdict(item) for item in self.findings],
            "notes": self.notes,
        }


def _same_json(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True, separators=(",", ":")) == json.dumps(
        right, sort_keys=True, separators=(",", ":")
    )


def _json_path(path: Any) -> str:
    parts = [str(part) for part in path]
    return "$" + "".join(f"[{part}]" if part.isdigit() else f".{part}" for part in parts)


def _context_blockers(baseline: dict[str, Any], candidate: dict[str, Any]) -> list[str]:
    left = baseline["context"]
    right = candidate["context"]
    blockers: list[str] = []

    if left["server_identity"] != right["server_identity"]:
        blockers.append("server_identity_mismatch")
    if left["protocol_version"] != right["protocol_version"]:
        blockers.append("protocol_version_mismatch")
    if not baseline["protocol_version_valid"] or not candidate["protocol_version_valid"]:
        blockers.append("invalid_protocol_revision")
    elif not baseline["protocol_known"] or not candidate["protocol_known"]:
        blockers.append("unknown_protocol_revision")
    if left["client"] != right["client"]:
        blockers.append("client_context_mismatch")
    if left["transport"] != right["transport"]:
        blockers.append("transport_mismatch")
    if left["capture"]["layer"] != right["capture"]["layer"]:
        blockers.append("capture_layer_mismatch")

    left_auth = left["authorization"]
    right_auth = right["authorization"]
    if not left_auth.get("fingerprint") or not right_auth.get("fingerprint"):
        blockers.append("authorization_fingerprint_missing")
    elif (
        left_auth["profile_id"] != right_auth["profile_id"]
        or left_auth["fingerprint"] != right_auth["fingerprint"]
    ):
        blockers.append("authorization_context_mismatch")

    if left["server_version"].lower() in {"unknown", "unspecified"} or right[
        "server_version"
    ].lower() in {"unknown", "unspecified"}:
        blockers.append("server_build_unknown")

    return list(dict.fromkeys(blockers))


def _make_finding(
    findings: list[Finding],
    rule_id: str,
    level: str,
    message: str,
    tool: str | None = None,
    **evidence: Any,
) -> None:
    findings.append(
        Finding(
            rule_id=rule_id,
            level=level,
            message=message,
            tool=tool,
            evidence=evidence,
        )
    )


def compare_snapshots(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    consumer_profile: dict[str, Any] | None = None,
) -> ComparisonReport:
    profile = consumer_profile or {
        "consumer": "unspecified",
        "required_tools": [],
        "required_tools_complete": False,
        "input_examples": [],
        "input_examples_complete": False,
    }
    findings: list[Finding] = []
    blockers = _context_blockers(baseline, candidate)
    uncertainty: list[str] = []
    definite_breaks = 0

    left_context = baseline["context"]
    right_context = candidate["context"]
    old_server_capabilities = left_context.get("server_capabilities", {})
    new_server_capabilities = right_context.get("server_capabilities", {})
    if not _same_json(old_server_capabilities, new_server_capabilities):
        uncertainty.append("server_capabilities_changed_beyond_tool_catalog_scope")
        _make_finding(
            findings,
            "MRC-CHANGE-003",
            "warning",
            "Server-declared capabilities changed. This release check analyzes tool catalogs "
            "only, so resource, prompt, or other capability impact is not established.",
            baseline_capabilities=old_server_capabilities,
            candidate_capabilities=new_server_capabilities,
        )
    old_instructions = left_context.get("server_instructions")
    new_instructions = right_context.get("server_instructions")
    if old_instructions != new_instructions:
        uncertainty.append("server_instructions_changed")
        _make_finding(
            findings,
            "MRC-CHANGE-004",
            "warning",
            "Server-provided instructions changed. Their behavioral impact is outside the "
            "current tool-contract analysis scope.",
            baseline_instructions_present=old_instructions is not None,
            candidate_instructions_present=new_instructions is not None,
        )
    left_capture = left_context.get("capture", {})
    right_capture = right_context.get("capture", {})
    left_provenance = left_capture.get("provenance", {})
    right_provenance = right_capture.get("provenance", {})
    left_tools_list = left_provenance.get("tools_list_response")
    right_tools_list = right_provenance.get("tools_list_response")
    if left_tools_list != right_tools_list and (
        left_tools_list is not None or right_tools_list is not None
    ):
        uncertainty.append("tools_list_response_metadata_changed")
        _make_finding(
            findings,
            "MRC-CHANGE-005",
            "warning",
            "The tools/list response metadata changed. Cache privacy scope, freshness "
            "hints, or result classification may affect client behavior, but this release "
            "check does not evaluate their runtime semantics.",
            baseline_response_metadata=left_tools_list,
            candidate_response_metadata=right_tools_list,
        )
    if left_context["protocol_version"] != right_context["protocol_version"]:
        _make_finding(
            findings,
            "MRC-CONTEXT-001",
            "warning",
            "Protocol revisions differ; a contract-surface difference cannot be "
            "attributed to the server release from these captures alone.",
            baseline_protocol=left_context["protocol_version"],
            candidate_protocol=right_context["protocol_version"],
        )
    for snapshot_name, snapshot in (("baseline", baseline), ("candidate", candidate)):
        if not snapshot["protocol_version_valid"]:
            _make_finding(
                findings,
                "MRC-CONTEXT-003",
                "warning",
                "The captured protocol revision is not a valid canonical YYYY-MM-DD value.",
                snapshot=snapshot_name,
                protocol_version=snapshot["context"]["protocol_version"],
            )
        elif not snapshot["protocol_known"]:
            _make_finding(
                findings,
                "MRC-CONTEXT-003",
                "warning",
                "The captured protocol revision is not recognized by this analyzer release.",
                snapshot=snapshot_name,
                protocol_version=snapshot["context"]["protocol_version"],
            )
        if snapshot["context"]["server_version"].lower() in {"unknown", "unspecified"}:
            _make_finding(
                findings,
                "MRC-CONTEXT-004",
                "warning",
                "The server build is unknown, so release-level attribution is not possible.",
                snapshot=snapshot_name,
            )
    for blocker in blockers:
        if blocker != "protocol_version_mismatch":
            _make_finding(
                findings,
                "MRC-CONTEXT-002",
                "warning",
                f"Comparison context is not equivalent: {blocker}.",
                blocker=blocker,
            )

    if not baseline["protocol_known"]:
        uncertainty.append("baseline_protocol_revision_not_known_to_this_release")
    if not candidate["protocol_known"]:
        uncertainty.append("candidate_protocol_revision_not_known_to_this_release")

    baseline_tools = baseline["tools"]
    candidate_tools = candidate["tools"]
    required_tools = set(profile["required_tools"])
    examples_by_tool: dict[str, list[dict[str, Any]]] = {}
    for example in profile["input_examples"]:
        examples_by_tool.setdefault(example["tool"], []).append(example)
        required_tools.add(example["tool"])

    removed = sorted(set(baseline_tools) - set(candidate_tools))
    added = sorted(set(candidate_tools) - set(baseline_tools))

    for name in removed:
        catalogs_complete = (
            left_context["capture"]["catalog_complete"]
            and right_context["capture"]["catalog_complete"]
        )
        is_required = name in required_tools
        if catalogs_complete and is_required and not blockers:
            definite_breaks += 1
            _make_finding(
                findings,
                "MRC-COMPAT-001",
                "error",
                "A tool required by the supplied consumer profile is absent from "
                "the complete candidate catalog.",
                tool=name,
                baseline_pointer=f"$.tools[{name!r}]",
                candidate_pointer=None,
            )
        elif catalogs_complete and is_required and blockers:
            uncertainty.append(f"required_tool_removal_not_attributable_for_{name}")
            _make_finding(
                findings,
                "MRC-EVIDENCE-008",
                "warning",
                "A required tool is absent from the candidate catalog, but capture "
                "contexts are not comparable; this observation cannot be attributed "
                "to the server release.",
                tool=name,
                blockers=blockers,
            )
        elif not catalogs_complete:
            uncertainty.append(f"tool_removal_unverifiable_for_{name}")
            _make_finding(
                findings,
                "MRC-EVIDENCE-001",
                "warning",
                "The tool is absent from the candidate capture, but at least one "
                "catalog is incomplete; absence is not evidence of deletion.",
                tool=name,
            )
        elif not profile["required_tools_complete"]:
            uncertainty.append(f"consumer_dependency_unknown_for_{name}")
            _make_finding(
                findings,
                "MRC-EVIDENCE-002",
                "warning",
                "The tool disappeared from a complete catalog, but the supplied "
                "consumer profile does not establish whether this consumer uses it.",
                tool=name,
            )
        else:
            _make_finding(
                findings,
                "MRC-COMPAT-002",
                "note",
                "The tool was removed, but the complete consumer profile does not "
                "declare it as a dependency.",
                tool=name,
            )

    for name in added:
        _make_finding(
            findings,
            "MRC-CHANGE-001",
            "note",
            "A tool was added to the candidate catalog.",
            tool=name,
        )

    absent_from_both = sorted(required_tools - set(baseline_tools) - set(candidate_tools))
    for name in absent_from_both:
        uncertainty.append(f"consumer_tool_not_observed_in_either_capture_{name}")
        _make_finding(
            findings,
            "MRC-EVIDENCE-007",
            "warning",
            "The supplied consumer profile declares this tool as a dependency, but "
            "the tool is absent from both observed catalogs; compatibility cannot be evaluated.",
            tool=name,
            baseline_catalog_complete=left_context["capture"]["catalog_complete"],
            candidate_catalog_complete=right_context["capture"]["catalog_complete"],
        )

    for name in sorted(set(baseline_tools) & set(candidate_tools)):
        old_tool = baseline_tools[name]
        new_tool = candidate_tools[name]
        old_input = old_tool["inputSchema"]
        new_input = new_tool["inputSchema"]
        input_changed = not _same_json(old_input, new_input)
        if input_changed:
            _make_finding(
                findings,
                "MRC-CHANGE-002",
                "note",
                "The declared input schema changed. Compatibility is evaluated "
                "against supplied consumer examples, not inferred from a raw diff.",
                tool=name,
                baseline_pointer=f"$.tools[{name!r}].inputSchema",
                candidate_pointer=f"$.tools[{name!r}].inputSchema",
            )

        if not _same_json(old_tool.get("outputSchema"), new_tool.get("outputSchema")):
            uncertainty.append(f"declared_output_schema_changed_for_{name}")
            _make_finding(
                findings,
                "MRC-EVIDENCE-003",
                "warning",
                "The declared output schema changed. This does not prove that runtime "
                "outputs changed or that a consumer is broken.",
                tool=name,
                baseline_has_output_schema="outputSchema" in old_tool,
                candidate_has_output_schema="outputSchema" in new_tool,
            )

        examples = examples_by_tool.get(name, [])
        baseline_valid_examples = 0
        for example in examples:
            old_validator = Draft202012Validator(old_input)
            try:
                old_validator.validate(example["input"])
            except ValidationError:
                _make_finding(
                    findings,
                    "MRC-EVIDENCE-004",
                    "note",
                    "A supplied consumer example is not accepted by the baseline "
                    "schema, so it cannot demonstrate a regression introduced by "
                    "the candidate.",
                    tool=name,
                    example_id=example["id"],
                )
                continue

            baseline_valid_examples += 1
            new_validator = Draft202012Validator(new_input)
            try:
                new_validator.validate(example["input"])
            except ValidationError as exc:
                attributable = not blockers
                if attributable:
                    definite_breaks += 1
                else:
                    uncertainty.append(f"input_regression_not_attributable_for_{name}")
                _make_finding(
                    findings,
                    "MRC-COMPAT-003",
                    "error" if attributable else "warning",
                    "A consumer input accepted by the baseline is rejected by the candidate schema."
                    if attributable
                    else "A consumer input regression was observed, but capture "
                    "contexts differ, so it cannot be attributed to this release.",
                    tool=name,
                    example_id=example["id"],
                    candidate_error_path=_json_path(exc.absolute_path),
                    candidate_error=exc.message,
                    baseline_accepted=True,
                    candidate_accepted=False,
                )

        if input_changed:
            if not examples:
                uncertainty.append(f"no_consumer_examples_for_changed_input_{name}")
                _make_finding(
                    findings,
                    "MRC-EVIDENCE-005",
                    "warning",
                    "The input schema changed but no consumer examples were supplied; "
                    "the compatibility impact is unknown.",
                    tool=name,
                )
            elif baseline_valid_examples == 0:
                uncertainty.append(f"no_baseline_valid_examples_for_{name}")
            elif not profile["input_examples_complete"]:
                uncertainty.append(f"consumer_example_corpus_not_declared_complete_for_{name}")

    if left_context["capture"]["layer"] != right_context["capture"]["layer"]:
        uncertainty.append("capture_layers_are_not_equivalent")
    if left_context["transport"] != right_context["transport"]:
        uncertainty.append("transports_are_not_equivalent")
    if left_context["client"] != right_context["client"]:
        uncertainty.append("client_versions_or_capabilities_differ")
    if left_context["authorization"] != right_context["authorization"]:
        uncertainty.append("authorization_contexts_are_not_equivalent")
    catalogs_complete = all(
        ctx["capture"]["catalog_complete"] for ctx in (left_context, right_context)
    )
    if not catalogs_complete:
        uncertainty.append("one_or_both_tool_catalogs_are_incomplete")
        _make_finding(
            findings,
            "MRC-EVIDENCE-006",
            "warning",
            "At least one tool catalog is incomplete. Conclusions about absent "
            "tools are withheld, while evidence about tools present in both captures "
            "can still be evaluated.",
        )
    if blockers:
        uncertainty.extend(blockers)

    comparable = not blockers
    if definite_breaks and comparable:
        status = "BREAKING"
    elif uncertainty:
        status = "INDETERMINATE"
    else:
        status = "NO_BREAK_FOUND"

    notes = [
        "NO_BREAK_FOUND means no break was found within the supplied evidence and "
        "analysis scope; it is not a proof of universal compatibility.",
        "A protocol version or client-context mismatch is not attributed to a server "
        "release without comparable captures.",
        "Authorization profile IDs and fingerprints are user-supplied context labels; "
        "they do not independently prove effective permissions.",
        "Input compatibility is example-based. Untested inputs may still be rejected.",
        "Output-schema changes describe declarations and do not establish runtime output behavior.",
        f"Consumer profile: {profile['consumer']}.",
    ]
    if status == "BREAKING" and blockers:
        status = "INDETERMINATE"

    counts = {
        "errors": sum(item.level == "error" for item in findings),
        "warnings": sum(item.level == "warning" for item in findings),
        "notes": sum(item.level == "note" for item in findings),
        "removed_tools": len(removed),
        "added_tools": len(added),
        "consumer_examples": len(profile["input_examples"]),
    }
    return ComparisonReport(
        status=status,
        comparable=comparable,
        baseline_digest=baseline["digest"],
        candidate_digest=candidate["digest"],
        blockers=blockers,
        findings=findings,
        summary=counts,
        notes=list(dict.fromkeys(notes + uncertainty)),
    )
