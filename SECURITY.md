# Security Policy

## Scope

MCP Release Check analyzes user-supplied MCP tool-catalog snapshots and consumer profiles locally. The current analyzer parses bounded JSON documents, validates tool input and optional output schemas with JSON Schema Draft 2020-12, and compares declared context and contract evidence.

The core analysis path does not connect to MCP servers, invoke declared tools, execute configuration commands, or fetch remote JSON Schema references. External schema references are rejected. Input files are untrusted and must not contain credentials.

## Reporting a vulnerability

Please do not publish exploit details for an unpatched vulnerability in a public issue. Use GitHub's private vulnerability reporting feature for this repository when available. If private reporting is unavailable, contact the maintainer through the contact method listed on the GitHub profile and request a private reporting channel.

Please include:
- A concise description of the issue and its impact.
- A minimal reproduction that uses synthetic data.
- The affected commit or release, if known.
- Any suggested mitigation.

Do not include real credentials, private customer manifests, or sensitive production data.

## Security design commitments

- Treat snapshots, consumer profiles, and schema content as untrusted input.
- Enforce size and nesting limits on JSON documents.
- Reject duplicate JSON object keys.
- Do not invoke declared MCP tools or connect to MCP servers during static analysis.
- Do not fetch external JSON Schema references.
- Do not require credentials, telemetry, or cloud services.
- Distinguish declared-contract findings from verified runtime behavior.
- Never silently suppress or rewrite source snapshots.
