# Security Policy

## Scope

MCP Tool Contract is intended to analyze supplied MCP tool definitions and related manifest files locally. The initial scaffold does not yet implement the analyzer.

## Reporting a vulnerability

Please do not publish exploit details for an unpatched vulnerability in a public issue. Use GitHub's private vulnerability reporting feature for this repository when it is available. If private reporting is unavailable, contact the maintainer through the contact method listed on the GitHub profile and request a private reporting channel.

Please include:
- A concise description of the issue and its impact.
- A minimal reproduction that uses synthetic data.
- Affected commit or release, if known.
- Any suggested mitigation.

Do not include real credentials, private customer manifests, or sensitive production data.

## Security design commitments

- Input files must be treated as untrusted data.
- Static analysis must not invoke declared MCP tools.
- No network access is required for core analysis.
- Findings must distinguish schema or metadata concerns from verified runtime vulnerabilities.
- Rules must not silently suppress or rewrite source manifests.
