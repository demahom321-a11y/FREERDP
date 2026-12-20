# Rule Catalog

## Status

No analyzer rules are implemented yet. This document defines the format future rules must follow.

## Required fields

Every rule must document:

- **ID:** stable identifier, for example `MTC-SCHEMA-001`.
- **Title:** short, specific name.
- **Severity:** `error`, `warning`, or `info`.
- **Rationale:** why the condition matters.
- **Detection:** the exact condition that triggers the rule.
- **Remediation:** practical steps to resolve the finding.
- **Limitations:** what the rule does not prove.
- **Tests:** valid and invalid fixtures, including boundary cases.

## Initial candidate areas

| Area | Candidate checks | Important limitation |
|---|---|---|
| Input schema | Missing schema, invalid schema type, malformed properties or required fields | Structural validity does not prove safe execution |
| Descriptions | Missing or ambiguous parameter descriptions | Language quality checks can be subjective |
| Annotations | Contradictory or suspicious combinations of declared hints | Hints are not enforcement |
| Compatibility | Removed tools, renamed parameters, narrowed accepted values | Breaking-change assessment depends on consumer behavior |
| Change review | Added or changed tool capabilities | Static diff cannot establish runtime impact |

## Severity policy

- **error:** the input is invalid for the documented contract or cannot be analyzed reliably.
- **warning:** a likely contract-quality or compatibility problem deserves maintainer review.
- **info:** useful context that is not itself a defect.

Security-sensitive wording must not inflate severity without evidence. Rules should explain uncertainty and avoid declaring an exploitable vulnerability from metadata alone.
