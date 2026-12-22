# MCP Release Check

**Evidence-aware MCP release compatibility and client context-transition research.**

MCP Release Check is a research-driven open-source engineering project investigating how MCP tool contracts and client-side context changes can be assessed with reproducible evidence. It combines an offline release-comparison tool with separately scoped experimental probes, a Python client adapter, and context-fencing/delivery primitives. Each lane publishes its own evidence boundary; a passing local experiment is not presented as production security proof.

The core comparator compares two saved MCP tool-catalog snapshots and asks whether the captures are comparable and whether concrete evidence shows that an identified consumer breaks.

It is not a generic manifest linter, live MCP scanner, or protocol conformance suite.

> **Status: early alpha (0.1.0, unreleased).** The repository dates to 2025-11-16 and retains an earlier, separate engineering baseline: a small RDP-oriented workflow under the former FREERDP identity. That work shared the practical, systems-oriented character of this project, but it was not an MCP implementation. On 2026-12-20, the repository was deliberately refocused into the present research and engineering project. The retained history documents the repository's technical lineage, not earlier MCP Release Check development, research findings, releases, users, or adoption. See [Project history](docs/project-history.md).

## Why this exists

A tool catalog is observed through a particular protocol revision, client, transport, authorization context and capture layer. A difference between two JSON files is not automatically a server-release regression.

The MCP 2026-07-28 revision uses per-request protocol metadata and a stateless core; earlier revisions use the legacy initialization model. A dual-era implementation may expose different behavior depending on protocol era. Tool definitions may declare outputSchema, while tool results may carry structuredContent. These contract surfaces must be interpreted in the context in which they were captured.

References:
- [MCP 2026-07-28 specification announcement](https://blog.modelcontextprotocol.io/posts/2026-07-28/)
- [MCP versioning and compatibility](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning)
- [MCP tools: structured content and output schemas](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)

## Verdicts

| Verdict | Meaning |
|---|---|
| BREAKING | Comparable captures contain concrete evidence that a declared consumer dependency or a previously accepted consumer input is no longer supported. |
| NO_BREAK_FOUND | No break was found within the supplied evidence and analyzed scope. This is not a proof of universal compatibility. |
| INDETERMINATE | Context differs, evidence is incomplete, a relevant change lacks consumer examples, or the observed evidence falls outside the analyzer's scope. |

A context mismatch never becomes a release-attributed breaking verdict. This applies to protocol, client, transport, authorization, capture layer, server capability and server-instruction differences.

Every comparison also emits deterministic `next_evidence` requests. An indeterminate report tells the operator the smallest additional capture or consumer example that could resolve the identified gap. These are instructions only: the CLI does not connect to servers, execute tools, or acquire credentials.

## Installation and quick start

Python 3.11 or newer is required. The CI matrix validates Python 3.11 through 3.15.

    python -m venv .venv
    # Activate the environment, then:
    python -m pip install .

Compare the included synthetic example:

    mcp-release-check compare \
      examples/baseline.snapshot.json \
      examples/candidate.snapshot.json \
      --consumer-profile examples/consumer-profile.json

The example adds a newly required customer_id. A consumer input accepted by the baseline and rejected by the candidate produces BREAKING.

Machine-readable reports:

    mcp-release-check compare baseline.json candidate.json --format json
    mcp-release-check compare baseline.json candidate.json --format sarif --output results.sarif

Exit codes: 0 = NO_BREAK_FOUND, 1 = BREAKING, 2 = INDETERMINATE or invalid input. Treat code 2 as requiring review.

## Import a saved MCP Inspector capture

Use the official MCP Inspector CLI to save initialize and tools/list JSON outputs:

    npx @modelcontextprotocol/inspector --cli --server-url "$MCP_SERVER_URL" --transport http --protocol-era modern --method initialize --format json > inspector-initialize.json
    npx @modelcontextprotocol/inspector --cli --server-url "$MCP_SERVER_URL" --transport http --protocol-era modern --method tools/list --format json > inspector-tools.json

Import the saved files locally:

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

The importer records source-file SHA-256 digests, client/server context, collector metadata, and the tools/list result/cache metadata. For protocol 2026-07-28 it enforces required resultType, cacheScope, and ttlMs fields. Original capture time is null unless you supply --captured-at with a timezone-aware ISO 8601 timestamp; imported_at is recorded separately. It detects nextCursor and marks a catalog incomplete rather than inferring deletion. It supports stdio and Streamable HTTP, not legacy SSE yet.

The importer does not execute Inspector, start a server or make network requests. Live collection is an explicit operator-run MCP Inspector CLI operation. For complete pagination, `import-tools-list-pages` verifies a locally saved JSON-RPC request/response chain and retains per-page hashes. See [the full capture guide](docs/inspector-import.md).

## Experimental context-transition assurance

MCP Release Check now includes an experimental evidence verifier for client-side context transitions. The first adapter probes the official TypeScript SDK's response-cache coordinator across reconnect boundaries. It covers the two cache scopes, same versus changed server identity, and whether a fresh post-reset value is overwritten by a stale pre-reset write. Two controls check normal invalidation and a fresh write.

The current pinned probe targets @modelcontextprotocol/client 2.6.0 at commit fae78de4b96fac9a5999e8dbbaf089750e60461f, in response to [upstream issue #3075](https://github.com/modelcontextprotocol/typescript-sdk/issues/3075). The test runs against the SDK's internal cache coordinator and an in-memory store. It is not yet a full Streamable HTTP or application-authorization test.

Verify an emitted local evidence bundle:

    mcp-release-check verify-context-transition context-transition-run.json --source-root . --format json --output context-transition-verdict.json

Exit codes: 0 = NO_VIOLATION_OBSERVED, 1 = OBSERVED_VIOLATION, 2 = INDETERMINATE or invalid input. Supplying --source-root recomputes the SDK-source and harness hashes. Without it, hashes remain declared provenance only.

This experiment does not by itself establish cross-principal disclosure, a production exploit, or prevalence across MCP clients. It is deliberately separate from the existing snapshot comparison verdict. See [the lab protocol and limitations](experiments/context-transition-lab/README.md).

## Experimental Context Epoch Fence

The lab now includes a small reference model for in-flight result fencing. An operation lease binds one request to fingerprints of the authorization context, server identity, protocol revision, and tool catalog. Any change advances a monotonic epoch, so an old result cannot be written to the cache or enqueued for delivery under the new context. The model explicitly rejects A → B → A revival and makes the final local commit atomic with the transition inside one process.

This builds on, rather than replaces, existing context-partitioning work in the Microsoft MCP caching tutorial and token-change handling in the TypeScript SDK. The module is not an OAuth validator, network proxy, distributed lock, rollback mechanism, or proof of a new vulnerability. See [Context Epoch Fence design, API and limits](docs/context-epoch-fence.md).

## Experimental same-host multi-process fencing

An optional SQLite backend persists Context Epoch Fence state across workers on one host and provides a durable queue of context-bound delivery intents. The separate `ContextBoundDeliveryDispatcher` drains that queue while holding and renewing a per-fence dispatch gate for the awaited send; transitions fail fast while the gate is active, and ambiguous sends become `unknown`, never replayed automatically. The new `InvocationEpochMailbox` adds a recipient-side check at publication and consumption: the request's trusted invocation ID and epoch must match the delivery record and the current SQLite fence. A receiver waits for explicit dispatcher settlement and releases payloads only after `sent`; it revalidates the epoch immediately before consumption. A Starlette ASGI integration test exercises the dispatcher-to-mailbox path. The mailbox itself is process-local, and the synthetic middleware in the test is not a production identity provider. See the [SQLite Context Epoch Authority guide](docs/sqlite-context-fence.md) for ordering semantics and limits.

## Experimental Python client adapter

An optional `mcp-adapter` extra pins the latest PyPI MCP Python SDK 2.4.0. The adapter also has a source-based CI compatibility lane for the official 2.4.1 Git tag, which is not yet available from PyPI. It adds a `ContextFencedMCPClient` for `tools/call` and `tools/list`. It disables the SDK response cache, retains one epoch lease across MRTR continuations, fences configured sampling/elicitation/roots callbacks, and blocks blind mutating or unknown retries. A bounded `list_tools_pages` helper validates cursor chains and duplicate tool names.

The adapter supports both the process-local in-memory fence and an experimental SQLite epoch authority for multiple processes on one host. `ContextBoundDeliveryDispatcher` consumes the durable queue, while `InvocationEpochMailbox` binds final request-side publication and consumption to the exact invocation ID and epoch. The mailbox is process-local and requires the host to create it from trusted middleware-derived request context; it does not validate OAuth credentials or replace authorization middleware. This is a research integration against the SDK's provisional middleware API, not a production policy gateway or multi-host fence. It does not prove a remote operation was rolled back or guarantee that a server's catalog remained immutable across pages. See the [Python client adapter guide](docs/python-client-adapter.md) for the threat model, setup, and limits.

## Experimental authorization context equivalence

The Context Equivalence Oracle compares facts projected by trusted host middleware. It distinguishes a credential refresh from an actual change to effective authorization: the same issuer, subject, OAuth client, resource audiences, tenant, scopes, roles, and policy revision can remain equivalent after token rotation, while a permission reduction or policy-revision change is different.

Its three outcomes are `EQUIVALENT`, `DIFFERENT`, and `INDETERMINATE`. Missing facts are not treated as explicitly empty values. The oracle can produce a domain-separated, host-keyed HMAC fingerprint for the authorization context, without placing raw claims or credential material in evidence output.

The comparator does not authenticate tokens or make authorization decisions. Hosts must supply verified facts and an authoritative policy revision; equivalence is only defined over the dimensions selected by the configured policy. The OIDC experiment uses a local ephemeral Keycloak issuer to validate this boundary with signed tokens. See the [Context Equivalence Oracle design and limits](docs/context-equivalence-oracle.md).

## Consumer profiles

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

Completeness flags are declarations made by the profile author, not independently verified facts. Input examples prove acceptance or rejection for those instances only.

## GitHub Action

The composite Action emits JSON and SARIF. The default `fail-on: INDETERMINATE` is fail-closed. Use `BREAKING` to fail only on a proven break, or `NEVER` for report-only use. See [the Action guide](docs/github-action.md).

## Safety and scope boundaries

- The core comparator and saved-capture importer read local files only. They do not connect to servers, invoke tools, execute commands, or make automatic network requests.
- The optional Python SDK adapter is network-capable through the host-configured MCP client; it is separately version-pinned and experimentally scoped. See [the adapter guide](docs/python-client-adapter.md).
- The optional delivery dispatcher sends through a host-supplied callback; its behavior depends on the host's protected result store, transport, and recipient-side invocation/epoch checks.
- JSON Schema Draft 2020-12 validation through the established jsonschema library.
- External $ref and $dynamicRef retrieval is rejected; local references must resolve.
- JSON inputs are bounded by size and nesting; schema nodes, tools, dependencies and examples have explicit count limits.
- Duplicate JSON keys, non-standard constants and non-finite numbers are rejected.
- The core analysis path does not collect credentials, secrets, or telemetry. Host integrations remain responsible for their own data handling.
- Output-schema changes are declaration changes, not runtime-output failures.
- This is not the official MCP conformance suite and does not establish runtime behavior.

## Development

    python -m pip install -e ".[dev]"
    ruff check .
    ruff format --check .
    pytest
    python -m build --sdist --wheel
    python -m twine check dist/*

## Project status and release gates

The CI matrix validates Python 3.11–3.15, runs tests, builds wheel/sdist, checks distribution metadata and installs the built wheel. A separate workflow smoke-tests the composite GitHub Action.

The project has a passing controlled Inspector E2E test and a pinned mcpward 1.3.0 behavioral comparison on a deterministic local fixture. It still requires a public-server capture, independent maintainer reproduction and broader accuracy evidence before any 1.0 or superiority claim. No external adoption is claimed. See [Architecture](docs/architecture.md), [Project history](docs/project-history.md), [Protocol context](docs/protocol-context.md), [Rule catalog](docs/rule-catalog.md), [Competitive landscape](docs/competitive-landscape.md), [Benchmark protocol](docs/benchmark-protocol.md), [Roadmap](docs/roadmap.md), [Release checklist](docs/release-checklist.md), [Security Policy](SECURITY.md), [Governance](GOVERNANCE.md), and [Code of Conduct](CODE_OF_CONDUCT.md).

## Project history

The repository's earlier life was a separate, small RDP-oriented workflow and engineering effort under the FREERDP identity. That earlier work had a comparable hands-on, systems-oriented engineering focus, which provides continuity in the repository's practical approach to building and validating software. Its RDP implementation and problem domain were distinct, and it did not provide MCP functionality or form the code base for the current MCP components. On 2026-12-20, the repository was intentionally redirected into this research-led MCP compatibility and context-transition project. The repository creation date and older commits must not be read as the start date of the current project or as evidence of prior MCP releases, findings, users, or adoption. The full timeline and claim boundaries are recorded in [docs/project-history.md](docs/project-history.md).

## License

MIT. See [LICENSE](LICENSE).
