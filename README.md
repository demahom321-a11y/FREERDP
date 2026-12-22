# MCP Release Check

**Evidence-aware compatibility assurance for Model Context Protocol (MCP) tool-catalog releases.**

MCP Release Check compares saved MCP tool-catalog snapshots and evaluates whether the available evidence demonstrates a break for a declared consumer. It first checks whether the captures are comparable, then analyzes consumer-linked contract evidence.

> **Project status: experimental alpha, version 0.1.0.** Snapshot formats and finding semantics may change before 1.0. The project has not been published to PyPI and does not claim external adoption.

The repository was transparently repurposed on 2026-12-20 from an unrelated minimal RDP workflow. Earlier Git history is retained for provenance only; it is not evidence of earlier MCP Release Check development, users, or adoption.

## Contents

- [What it does](#what-it-does)
- [Verdicts](#verdicts)
- [Installation](#installation-and-quick-start)
- [Importing MCP Inspector captures](#import-a-saved-mcp-inspector-capture)
- [Consumer profiles](#consumer-profiles)
- [GitHub Action](#github-action)
- [Security and privacy](#security-and-privacy)
- [Limitations](#limitations-and-evidence-boundaries)
- [Development](#development)
- [Project status](#project-status-and-release-gates)
- [Documentation](#documentation)
- [Contributing and support](#contributing-and-support)
- [License](#license)

## What it does

A tool catalog is observed through a particular protocol revision, client, transport, authorization context, and capture layer. A difference between two JSON files is not automatically a server-release regression.

MCP Release Check therefore separates capture comparability from compatibility evidence. It can:

- Compare versioned baseline and candidate snapshots.
- Check whether protocol, client, transport, authorization labels, and capture context are sufficiently comparable.
- Evaluate declared consumer tool dependencies and concrete input examples.
- Detect a supplied input accepted by the baseline schema but rejected by the candidate schema.
- Preserve source-file hashes and capture provenance for supported MCP Inspector imports.
- Detect incomplete catalogs and avoid treating missing pages as tool removals.
- Produce deterministic text, JSON, and SARIF 2.1 reports.
- Emit deterministic `next_evidence` requests when the available evidence is insufficient.

The MCP 2026-07-28 revision uses per-request protocol metadata and a stateless core; earlier revisions use the legacy initialization model. Tool definitions may declare `outputSchema`, while tool results may carry `structuredContent`. These surfaces must be interpreted in the context in which they were captured.

Protocol references:
- [MCP 2026-07-28 specification announcement](https://blog.modelcontextprotocol.io/posts/2026-07-28/)
- [MCP versioning and compatibility](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning)
- [MCP tools: structured content and output schemas](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)

## Verdicts

| Verdict | Meaning |
|---|---|
| `BREAKING` | Comparable captures contain concrete evidence that a declared consumer dependency or a previously accepted consumer input is no longer supported. |
| `NO_BREAK_FOUND` | No break was found within the supplied evidence and analyzed scope. This is not proof of universal compatibility. |
| `INDETERMINATE` | Context differs, evidence is incomplete, a relevant change lacks consumer examples, or the observation is outside the analyzer's scope. |

A context mismatch never becomes a release-attributed breaking verdict. This includes protocol, client, transport, authorization, capture-layer, server-capability, and server-instruction differences.

Every comparison also emits deterministic `next_evidence` requests. These are instructions for an operator, not automated collection actions. The CLI does not connect to servers, execute tools, or acquire credentials.

## Installation and quick start

Python 3.11 or newer is required. The CI matrix currently validates Python 3.11 through 3.15.

```bash
python -m venv .venv
# Activate the environment, then:
python -m pip install .
```

Compare the included synthetic example:

```bash
mcp-release-check compare \
  examples/baseline.snapshot.json \
  examples/candidate.snapshot.json \
  --consumer-profile examples/consumer-profile.json
```

The example adds a newly required `customer_id`. A consumer input accepted by the baseline and rejected by the candidate produces `BREAKING` for that demonstrated input.

Machine-readable reports:

```bash
mcp-release-check compare baseline.json candidate.json --format json
mcp-release-check compare baseline.json candidate.json --format sarif --output results.sarif
```

Exit codes:

- `0`: `NO_BREAK_FOUND`
- `1`: `BREAKING`
- `2`: `INDETERMINATE` or invalid input

Treat exit code 2 as requiring review.

## Import a saved MCP Inspector capture

Use the official MCP Inspector CLI to save initialize and tools/list JSON outputs:

```bash
npx @modelcontextprotocol/inspector --cli --server-url "$MCP_SERVER_URL" --transport http --protocol-era modern --method initialize --format json > inspector-initialize.json
npx @modelcontextprotocol/inspector --cli --server-url "$MCP_SERVER_URL" --transport http --protocol-era modern --method tools/list --format json > inspector-tools.json
```

Import the saved files locally:

```bash
mcp-release-check import-inspector \
  inspector-tools.json \
  inspector-initialize.json \
  --server-identity "https://example.test/mcp" \
  --transport http \
  --client-version "YOUR_INSPECTOR_VERSION" \
  --client-name "inspector-cli" \
  --authorization-profile "production-read-only" \
  --authorization-fingerprint "sha256:NON_SECRET_CONTEXT_FINGERPRINT" \
  --protocol-era modern \
  --output snapshots/release-1.0.0.json
```

The importer records source-file SHA-256 digests, client/server context, collector metadata, and tools/list result/cache metadata. Original capture time is null unless you supply `--captured-at` with a timezone-aware ISO 8601 timestamp; `imported_at` is recorded separately.

It detects `nextCursor` and marks a catalog incomplete rather than inferring deletion. For protocol 2026-07-28 it enforces required `resultType`, `cacheScope`, and `ttlMs` fields. The importer supports stdio and Streamable HTTP, not legacy SSE.

The importer does not execute Inspector, start a server, or make network requests. Live collection is an explicit operator-run MCP Inspector CLI operation. For complete pagination, `import-tools-list-pages` verifies a locally saved JSON-RPC request/response chain and retains per-page hashes. See the [full capture guide](docs/inspector-import.md).

## Experimental context-transition assurance

MCP Release Check now includes an experimental evidence verifier for client-side context transitions. The first adapter probes the official TypeScript SDK's response-cache coordinator across reconnect boundaries. It covers the two cache scopes, same versus changed server identity, and whether a fresh post-reset value is overwritten by a stale pre-reset write. Two controls check normal invalidation and a fresh write.

The current pinned probe targets @modelcontextprotocol/client 2.6.0 at commit be37b5cdb5842d3ba256162956489f1fdc06ab3a, in response to [upstream issue #3075](https://github.com/modelcontextprotocol/typescript-sdk/issues/3075). The test runs against the SDK's internal cache coordinator and an in-memory store. It is not yet a full Streamable HTTP or application-authorization test.

Verify an emitted local evidence bundle:

    mcp-release-check verify-context-transition context-transition-run.json --source-root . --format json --output context-transition-verdict.json

Exit codes: 0 = NO_VIOLATION_OBSERVED, 1 = OBSERVED_VIOLATION, 2 = INDETERMINATE or invalid input. Supplying --source-root recomputes the SDK-source and harness hashes. Without it, hashes remain declared provenance only.

This experiment does not by itself establish cross-principal disclosure, a production exploit, or prevalence across MCP clients. It is deliberately separate from the existing snapshot comparison verdict. See [the lab protocol and limitations](experiments/context-transition-lab/README.md).

## Experimental Context Epoch Fence

The lab now includes a small reference model for in-flight result fencing. An operation lease binds one request to fingerprints of the authorization context, server identity, protocol revision, and tool catalog. Any change advances a monotonic epoch, so an old result cannot be written to the cache or enqueued for delivery under the new context. The model explicitly rejects A → B → A revival and makes the final local commit atomic with the transition inside one process.

This builds on, rather than replaces, existing context-partitioning work in the Microsoft MCP caching tutorial and token-change handling in the TypeScript SDK. The module is not an OAuth validator, network proxy, distributed lock, rollback mechanism, or proof of a new vulnerability. See [Context Epoch Fence design, API and limits](docs/context-epoch-fence.md).

## Consumer profiles

A consumer profile can identify required tools and provide concrete input examples:

```json
{
  "consumer": "my-client",
  "required_tools": ["search"],
  "required_tools_complete": true,
  "input_examples": [
    {"id": "search-smoke", "tool": "search", "input": {"query": "MCP"}}
  ],
  "input_examples_complete": true
}
```

Completeness flags are declarations made by the profile author, not independently verified facts. Input examples prove acceptance or rejection for those instances only.

## GitHub Action

The composite Action emits JSON and SARIF. The default `fail-on: INDETERMINATE` is fail-closed. Use `BREAKING` to fail only on a demonstrated break, or `NEVER` for report-only use. See the [Action guide](docs/github-action.md).

## Security and privacy

- The comparison engine and importers operate on local files.
- No credentials, secrets, telemetry, or automatic uploads are required.
- The analyzer does not connect to MCP servers or invoke declared tools.
- External JSON Schema `$ref` and `$dynamicRef` retrieval is rejected; local references must resolve.
- JSON inputs are bounded by size and nesting, with explicit limits on schema nodes, tools, dependencies, and examples.
- Duplicate JSON keys, non-standard constants, and non-finite numbers are rejected.
- Treat snapshots and consumer profiles as untrusted input. Do not commit credentials, tokens, cookies, or private customer data.

To report a security vulnerability, use the repository's **Security** tab and **Report a vulnerability** private reporting flow. Do not publish unpatched vulnerability details in a public issue. See [SECURITY.md](SECURITY.md).

## Limitations and evidence boundaries

MCP Release Check is not:

- A live MCP server scanner or runtime conformance suite.
- The official MCP conformance suite.
- A credential validator, authorization auditor, or production security gateway.
- Proof that a server's runtime behavior matches its declared schemas.
- Proof of universal compatibility based on a finite set of consumer examples.

Output-schema changes are declaration changes, not runtime-output failures. A passing result means only that no break was found within the supplied evidence and implemented analysis scope.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
python -m build --sdist --wheel
python -m twine check dist/*
```

## Project status and release gates

The CI matrix validates Python 3.11–3.15, runs tests, builds wheel/sdist distributions, checks distribution metadata, and installs the built wheel. A separate workflow smoke-tests the composite GitHub Action.

The project has a passing controlled Inspector E2E test and a pinned mcpward 1.3.0 behavioral comparison on a deterministic local fixture. It still requires a public-server capture, independent maintainer reproduction, and broader accuracy evidence before any 1.0 or superiority claim. No external adoption is claimed.

See [Architecture](docs/architecture.md), [Protocol context](docs/protocol-context.md), [Rule catalog](docs/rule-catalog.md), [Competitive landscape](docs/competitive-landscape.md), [Benchmark protocol](docs/benchmark-protocol.md), [Roadmap](docs/roadmap.md), and [Release checklist](docs/release-checklist.md).

## Documentation

| Document | Purpose |
|---|---|
| [Architecture](docs/architecture.md) | Data flow, evidence model, trust boundaries, and verdict semantics |
| [Inspector import guide](docs/inspector-import.md) | Capture and import saved Inspector output |
| [GitHub Action guide](docs/github-action.md) | Configure CI reporting and failure behavior |
| [Protocol context](docs/protocol-context.md) | Protocol-era and capture-context assumptions |
| [Rule catalog](docs/rule-catalog.md) | Finding identifiers and interpretation |
| [Benchmark protocol](docs/benchmark-protocol.md) | Controlled comparison method and limits |
| [Roadmap](docs/roadmap.md) | Planned work and 1.0 release gates |
| [Release checklist](docs/release-checklist.md) | Publication and validation controls |

## Contributing and support

Contributions are welcome when they include reproducible evidence, focused tests, and accurate documentation. Read [CONTRIBUTING.md](CONTRIBUTING.md) and follow the [Code of Conduct](CODE_OF_CONDUCT.md).

For usage questions and reproducible defects, see [SUPPORT.md](SUPPORT.md). For security issues, use private vulnerability reporting as described in [SECURITY.md](SECURITY.md).

## Project history

The repository was previously named FREERDP and contained a minimal, unrelated RDP workflow. It was repurposed transparently on 2026-12-20. The preserved Git history does not represent earlier MCP Release Check development, users, or adoption.

## License

MIT. See [LICENSE](LICENSE).
