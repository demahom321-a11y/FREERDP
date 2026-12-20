# MCP Release Check

**Evidence-aware compatibility assurance for Model Context Protocol releases.**

MCP Release Check compares two saved tool-catalog snapshots and asks two separate questions:

1. Are these captures comparable enough to support a release-level conclusion?
2. Within that comparable evidence, is there a demonstrated break for the supplied consumer profile?

It is deliberately not a generic manifest linter, live MCP scanner, or protocol conformance suite.

> **Status: early alpha (0.1.0).** The first local comparison engine and three-state verdict are implemented. The format and rules are experimental and may change before 1.0. The repository was transparently repurposed on 2026-12-20; earlier Git history belongs to an unrelated minimal RDP workflow and is not evidence of prior MCP development or adoption.

## Why this exists

A tool catalog is observed through a particular protocol revision, client, transport, authorization context, and capture layer. A difference between two JSON files is not automatically a server-release regression.

The MCP 2026-07-28 revision uses per-request protocol metadata and a stateless core; earlier revisions use the legacy initialization model. A dual-era implementation may expose different behavior depending on which protocol era the client uses. MCP tool definitions may also declare outputSchema, while tool results may carry structuredContent. Those are related contract surfaces, but an observed difference must be interpreted in its capture context.

This project therefore keeps protocol/client context and the observed contract separate. A mismatch in context produces an INDETERMINATE result rather than an invented server regression. Unknown server build labels and unknown or malformed protocol revision strings are retained in the report as evidence gaps.

References:
- [MCP 2026-07-28 specification announcement](https://blog.modelcontextprotocol.io/posts/2026-07-28/)
- [MCP versioning and compatibility](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning)
- [MCP tools: structured content and output schemas](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)

## Verdicts

| Verdict | Meaning |
|---|---|
| BREAKING | Comparable captures contain concrete evidence that a declared consumer dependency or a previously accepted consumer input is no longer supported. |
| NO_BREAK_FOUND | No break was found within the supplied evidence and analyzed scope. This is not a proof of universal compatibility. |
| INDETERMINATE | Context differs, evidence is incomplete, a relevant change lacks consumer examples, or the observed evidence cannot support attribution. |

BREAKING is emitted only when the capture contexts are comparable. If a candidate rejects an example but the protocol, client, transport, authorization fingerprint, or capture layer differs, the result is INDETERMINATE.

## Quick start

Python 3.11 or newer is required.

    python -m venv .venv
    # Activate the environment, then:
    python -m pip install -e ".[dev]"

    mcp-release-check compare \
      examples/baseline.snapshot.json \
      examples/candidate.snapshot.json \
      --consumer-profile examples/consumer-profile.json

The synthetic example intentionally adds a newly required customer_id. The consumer example was accepted by the baseline and is rejected by the candidate, so the expected verdict is BREAKING. The project imports saved MCP Inspector CLI captures; it does not itself connect to servers or launch their commands.

Machine-readable reports:

    mcp-release-check compare baseline.json candidate.json --format json
    mcp-release-check compare baseline.json candidate.json --format sarif --output results.sarif

Exit codes are CI-friendly:

| Code | Verdict |
|---:|---|
| 0 | NO_BREAK_FOUND |
| 1 | BREAKING |
| 2 | INDETERMINATE or invalid input |

Treat exit code 2 as requiring human review, not as success.

## Snapshot format

Each snapshot contains:

- schema_version: currently 1.
- context.server_identity and context.server_version.
- context.protocol_version.
- context.client: name, version, and declared capabilities.
- context.server_capabilities: capabilities reported by the server's initialize response.
- context.transport.
- context.authorization: a profile label and optional fingerprint.
- context.capture: capture layer (wire, sdk, or manual) and catalog_complete.
- tools: tool names and their inputSchema, plus optional outputSchema and descriptive metadata.

See the baseline example and candidate example.

Authorization profile IDs and fingerprints are user-supplied labels. They do not prove the effective permissions granted by a server. Never put OAuth tokens, passwords, cookies, or other credentials in a snapshot.

## Consumer profile

A consumer profile can identify required tools and provide concrete input examples:

    {
      "consumer": "my-client",
      "required_tools": ["search"],
      "required_tools_complete": true,
      "input_examples": [
        {"id": "search-smoke", "tool": "search", "input": {"query": "MCP"}}
      ],
      "input_examples_complete": true
    }

The completeness flags describe the coverage of the consumer profile supplied by its author. They are declarations, not independently verified facts. Input examples provide evidence for those instances only; they do not prove compatibility for every possible input.

## Safety and scope boundaries

- The comparison engine and Inspector importer operate on local files only. They do not connect to servers, invoke tools, execute commands, or make network requests. Live collection is an explicit, separate MCP Inspector CLI operation run by the operator.
- JSON Schema Draft 2020-12 validation through the established jsonschema library.
- External $ref and $dynamicRef retrieval is rejected; local fragment references must resolve within the supplied schema. Non-standard JSON constants and non-finite numbers are rejected.
- Input files are size- and nesting-bounded.
- No OAuth secrets, credentials, or telemetry.
- Output-schema changes are reported as declaration changes, not runtime-output failures.
- This is not the official MCP conformance suite and does not establish runtime behavior.

## Development

    python -m pip install -e ".[dev]"
    ruff check .
    ruff format --check .
    pytest

See [Architecture](docs/architecture.md), [Protocol context](docs/protocol-context.md), [Rule catalog](docs/rule-catalog.md), [Inspector import](docs/inspector-import.md), [Competitive landscape](docs/competitive-landscape.md), the [GitHub Action guide](docs/github-action.md), and [Contributing](CONTRIBUTING.md). Reusable action metadata is defined in action.yml.

## Project history

The repository was previously named FREERDP and contained a minimal, unrelated RDP workflow. The project was repurposed transparently on 2026-12-20. The preserved Git history is historical provenance only; it does not represent earlier MCP Release Check development, users, or adoption.

## License

MIT. See LICENSE.


## Import a saved MCP Inspector capture

Use the official MCP Inspector CLI to save initialize and tools/list JSON outputs, then import them locally:

    mcp-release-check import-inspector \
      inspector-tools.json \
      inspector-initialize.json \
      --server-identity "https://example.test/mcp" \
      --transport http \
      --client-version "YOUR_INSPECTOR_VERSION" \
      --authorization-profile "production-read-only" \
      --authorization-fingerprint "sha256:NON_SECRET_CONTEXT_FINGERPRINT" \
      --protocol-era modern \
      --output snapshots/release-1.0.0.json

The importer records source-file SHA-256 digests and context metadata. It refuses to store URL credentials or query strings, and marks a catalog incomplete when the Inspector output contains nextCursor. It does not execute Inspector, start a server, or perform network requests. See [the full capture guide](docs/inspector-import.md).

Live collection is a separate, operator-run MCP Inspector CLI operation. Keep the server build and capture context stable between the initialize and tools/list captures.


## Import a saved MCP Inspector capture

Use the official MCP Inspector CLI to save initialize and tools/list JSON outputs, then import them locally:

    mcp-release-check import-inspector \
      inspector-tools.json \
      inspector-initialize.json \
      --server-identity "https://example.test/mcp" \
      --transport http \
      --client-version "YOUR_INSPECTOR_VERSION" \
      --authorization-profile "production-read-only" \
      --authorization-fingerprint "sha256:NON_SECRET_CONTEXT_FINGERPRINT" \
      --protocol-era modern \
      --output snapshots/release-1.0.0.json

The importer records hashes of both source files, server-declared capabilities, and capture metadata. It refuses to store URL credentials or query strings, and marks a catalog incomplete when the Inspector output contains nextCursor. It does not execute Inspector, start a server, or perform network requests. See [the full capture guide](docs/inspector-import.md).

The comparison engine analyzes tool catalogs. If server capabilities change outside the tool surface (for example resources or prompts) it reports an indeterminate scope finding instead of silently ignoring those surfaces. Read the [benchmark protocol](docs/benchmark-protocol.md) and [competitive landscape](docs/competitive-landscape.md) before making comparative product claims.
