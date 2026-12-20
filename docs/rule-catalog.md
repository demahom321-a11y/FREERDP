# Rule catalog

This catalog describes the first implemented comparison rules. Rule IDs are stable within the 0.1.x series; changes may occur before 1.0.

| Rule ID | Level | Meaning | Limitation |
|---|---|---|---|
| MRC-CONTEXT-001 | warning | Protocol revisions differ; do not attribute observed differences to the server release. | Does not establish which side is correct. |
| MRC-CONTEXT-002 | warning | A comparability dimension differs or is incomplete. | User-supplied context may itself be inaccurate. |
| MRC-CONTEXT-003 | warning | Protocol revision is malformed or unrecognized by this analyzer release. | A future protocol revision may be valid but not yet supported by this release. |
| MRC-CONTEXT-004 | warning | Server build identity is unknown. | Cannot attribute changes to a specific server release. |
| MRC-COMPAT-001 | error | A required consumer tool is absent from a complete candidate catalog. | Requires a complete consumer dependency profile. |
| MRC-COMPAT-003 | error | A consumer input accepted by the baseline is rejected by the candidate. | Proves only the supplied input instance. |
| MRC-EVIDENCE-001 | warning | A missing tool cannot be confirmed because a catalog is incomplete. | Does not prove the tool still exists. |
| MRC-EVIDENCE-002 | warning | Consumer dependency information is incomplete for a removed tool. | Requires better consumer evidence. |
| MRC-EVIDENCE-003 | warning | A declared output schema changed. | Does not prove runtime output changed. |
| MRC-EVIDENCE-004 | note | A supplied input example was not accepted by the baseline. | It cannot serve as regression evidence. |
| MRC-EVIDENCE-005 | warning | An input schema changed without consumer examples. | Compatibility remains unknown. |
| MRC-EVIDENCE-006 | warning | One or both catalogs are incomplete; absence-based conclusions are withheld while common observed tools can still be evaluated. | Does not establish that the catalog contains every tool. |
| MRC-EVIDENCE-007 | warning | A tool declared as a consumer dependency is absent from both observed catalogs. | It may be a profile mismatch or a capture/completeness issue; no release regression can be inferred. |
| MRC-EVIDENCE-008 | warning | A required tool is absent from the candidate catalog but capture contexts differ. | The absence cannot be attributed to the server release. |
| MRC-CHANGE-001 | note | A tool was added. | Additions are not automatically non-breaking for every consumer. |
| MRC-CHANGE-002 | note | A declared input schema changed. | Raw schema change is not itself proof of a breaking input. |
| MRC-CHANGE-003 | warning | Server-declared capabilities changed outside the compared tool-catalog scope. | Resource, prompt, and other capability impacts are not analyzed by this release. |
| MRC-CHANGE-004 | warning | Server-provided instructions changed. | Behavioral impact of instructions is not evaluated by the tool-contract engine. |
| MRC-CHANGE-005 | warning | tools/list result classification or cache metadata changed. | Cache privacy scope, freshness, and runtime effects are not fully analyzed in this release. |

## Severity and verdict policy

Findings describe observations. The overall verdict is computed separately:

- BREAKING requires comparable context and concrete consumer-linked evidence.
- NO_BREAK_FOUND means no break was found within the supplied scope.
- INDETERMINATE means the evidence cannot support a reliable conclusion.

A warning must never be silently promoted to a proven runtime failure.
