# MCP Conformance Python client harness

This directory contains a deliberately small **real MCP client** harness for
the official MCP Conformance v0.2.0 client runner.

The first required scenario is `tools_call`, executed against protocol
`2026-07-28`. The Conformance runner starts its scenario server and appends
the server URL as the final command-line argument. The harness reads the
scenario and protocol environment variables, then drives the official Python
SDK through this project's `ContextFencedMCPClient` adapter.

## Reproduction

From the repository root, after installing this package with the optional
`mcp-adapter` extra and the pinned Python SDK 2.4.1 source distribution:

```bash
node vendor/conformance/dist/index.js client \
  --command "python tests/conformance/client.py" \
  --scenario tools_call \
  --spec-version 2026-07-28 \
  --timeout 30000 \
  --output-dir conformance-results \
  --verbose
```

The CI workflow checks out the Conformance and Python SDK sources by immutable
commit, builds the Conformance runner, and preserves its raw checks/stdout/stderr
alongside a SHA-256 evidence manifest.

## Scope

- This tests a real Python MCP client against the official Conformance
  scenario server. It does not run the offline snapshot comparator as a
  substitute for a protocol client.
- The initial lane exercises only `tools_call`. It is not a claim that the
  full client, server, extension, or authorization suites pass.
- Context fingerprints are synthetic. This harness does not use real OAuth
  credentials, validate JWTs, or test a production identity provider.
- The result is a protocol/client integration observation. The separate
  epoch-fence, OIDC, Tasks/Events, and SQLite assurance lanes remain distinct.
