# Security Policy

## Supported versions

MCP Release Check is experimental alpha software. Security fixes are developed against the current default-branch state. Older snapshots, forks, and unpublished development branches may not receive backported fixes.

The project does not currently make a long-term support or security-maintenance guarantee for any release line.

## Scope

MCP Release Check analyzes user-supplied MCP tool-catalog snapshots and consumer profiles locally. The current analyzer parses bounded JSON documents, validates tool input and optional output schemas with JSON Schema Draft 2020-12, and compares declared context and contract evidence.

The comparison engine and local importers do not connect to MCP servers, invoke declared tools, execute configuration commands, or fetch remote JSON Schema references. External schema references are rejected.

The following are relevant security boundaries:

- Untrusted snapshot, consumer-profile, and schema input.
- JSON parsing, nesting, size, and schema-complexity limits.
- Local JSON Schema reference resolution.
- Report generation and handling of potentially sensitive source metadata.
- Build, packaging, GitHub Actions, and dependency-update workflows in this repository.

A finding about an upstream MCP server or third-party integration should identify the affected upstream component and distinguish its behavior from this local analyzer.

## Reporting a vulnerability

**Use GitHub private vulnerability reporting for this repository.**

1. Open the repository's **Security** tab.
2. Select **Report a vulnerability**.
3. Submit the report through the private advisory form.

Please do not publish exploit details, proof-of-concept code, or unpatched vulnerability information in a public issue, discussion, or pull request.

If the private reporting control is temporarily unavailable, contact the maintainer through the GitHub profile and request a private reporting channel. Do not send credentials or sensitive production data.

## What to include

A useful report should include, where possible:

- A concise description of the affected component and security impact.
- The affected commit, tag, or package version.
- A minimal reproduction using synthetic data.
- Expected and observed behavior.
- Relevant logs or stack traces after removing secrets and personal data.
- A suggested mitigation, if known.

Do not include real credentials, access tokens, cookies, private customer manifests, or sensitive production data. Redact personal information and use synthetic examples.

## Coordinated disclosure and response

The maintainer will review reports privately and may request additional information needed to reproduce the issue. Please allow time for triage and remediation before public disclosure.

There is no guaranteed response or remediation deadline. Any disclosure date should be coordinated with the maintainer and affected upstream projects where applicable. Do not assume that submitting a report creates an entitlement to a bounty or other payment.

## Security design commitments

- Treat snapshots, consumer profiles, and schema content as untrusted input.
- Enforce size and nesting limits on JSON documents.
- Reject duplicate JSON object keys and non-standard numeric constants.
- Do not invoke declared MCP tools or connect to MCP servers during static analysis.
- Do not fetch external JSON Schema references.
- Do not require credentials, telemetry, cloud services, or automatic uploads.
- Distinguish declared-contract findings from verified runtime behavior.
- Never silently suppress or rewrite source snapshots.
- Keep security reports private until a coordinated disclosure decision is made.

## Out of scope

Unless a concrete security impact on this repository is demonstrated, the following are generally not security vulnerabilities in MCP Release Check:

- A tool-catalog difference that the analyzer correctly reports as evidence or uncertainty.
- A result that is indeterminate because the supplied capture context is incomplete or incomparable.
- Runtime behavior of an MCP server that the local analyzer never contacted.
- Vulnerabilities in third-party software without a demonstrated impact through this repository.
- Findings that depend solely on credentials or private data intentionally placed in user-controlled input files.

Reports outside this scope may still be useful as ordinary bug reports or upstream reports. Please use the appropriate private channel when the report contains undisclosed security details.
