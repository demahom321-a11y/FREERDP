# Phase 0: controlled MCP competitor comparison

**Status:** Reproducible CI harness under validation. This is a synthetic local
fixture, not an external MCP service and not a production security test.

## Purpose

Run three pinned tools through their own supported CLI entrypoints against one
synthetic fixture server, then compare their native observations with the
Cache Boundary Lab's authenticated two-principal Redis oracle. The benchmark
does not assign identical pass/fail criteria to products that solve different
problems.

## Fixture topology

The same Python MCP SDK server exposes two endpoints:

- `/conformance/mcp`: unauthenticated, invariant catalog for the
  MCP Conformance 0.2.0 caching scenario. It implements all five cacheable
  result methods exercised by that scenario: `tools/list`, `prompts/list`,
  `resources/list`, `resources/templates/list`, and `resources/read`.
- `/auth/mcp`: requires one of two synthetic bearer tokens. Tenant A and
  tenant B receive different tool catalogs, but both `tools/list` responses
  deliberately carry `cacheScope=public` and the same valid `ttlMs`. Each
  catalog has two pages with a consistent `cacheScope`. Its `resources/list`
  exposes one stable resource descriptor for `phase0://resource/private`,
  identical for both principals and marked public. The corresponding
  `resources/read` handler returns tenant-specific content for that URI with
  `cacheScope=private`; the advertised method-level cache hint is private too.
  This lets native checkers read the listed resource while the custom oracle
  verifies that the response body remains partitioned by principal.
  The same five result methods are registered on this endpoint so native
  cache-hint checks do not fail with unsupported-method responses.

The fixture's `/_phase0/metrics` endpoint counts server-side tool-list calls,
allowing the custom oracle to distinguish a Redis cache replay from a new
server request, including the private-scope isolation check. Tokens and tenant
identities are test-only constants mapped through the official Python SDK
Bearer middleware.

## Pinned native runs

| Tool | Pinned version | Native entrypoint in this harness | What it measures here |
|---|---:|---|---|
| MCP Conformance | 0.2.0 | `conformance server --scenario caching` | Required cache hints and valid values on the invariant public endpoint. The selected CLI scenario does not supply two bearer principals. |
| MCPJam CLI | 7.4.0 | `mcpjam conformance run` | Cache-hint coverage, valid `ttlMs/cacheScope`, and page-to-page scope consistency, run separately with tenant A and tenant B credentials. |
| RugSnare | 1.8.0 | `rugsnare scan` then `rugsnare diff` | Tool-catalog definition drift between the tenant-A baseline and tenant-B live listing. This is not a cacheScope or response-cache test. |

The custom Cache Boundary Lab oracle uses the official Python SDK 2.4.0
client, the authenticated fixture, and a disposable Redis 7.4.2 service. It
compares the two direct responses under their verified test subjects, then
checks whether tenant B receives tenant A's shared public-cache entry without
a third server call, and whether a private `resources/read` response is kept in
each principal's partition. The private control also confirms that a repeat
read by tenant B is served from tenant B's cache without another server call.

## Expected interpretation

- Conformance and MCPJam may pass their native hint checks because the fixture
  emits syntactically valid cache hints. That does not prove that the declared
  public response is interchangeable across principals.
- RugSnare is expected to report tool-definition drift between the two
  principals. That detects a changing tool contract, not the semantics of
  `cacheScope`.
- The custom oracle is expected to report
  `PUBLIC_VARIANCE_DETECTED` and to observe the Redis cross-principal replay.
- The private control is expected to return each tenant's own
  `cacheScope=private` resource, record a server call for both principals, and
  serve tenant B's repeated read from its own cache without another server call.
- A tool result is not described as "failing" when the tested behavior is
  outside that tool's native scope.

## Reproduction and evidence

Run in CI with:

```bash
python -m pip install "mcp==2.4.0" "redis==5.2.1" "uvicorn==0.34.2"
bash scripts/run_phase0_competitor_comparison.sh
```

The runner writes `environment.json`, raw standard output/error, Conformance wire artifacts,
MCPJam JSON summaries, RugSnare baseline/diff JSON, the oracle result, exit
codes, and a SHA-256 manifest under
`MCPRC_COMPARISON_OUT`. The CI artifact is retained for 30 days.

The manifest hashes the visible files included in the uploaded ZIP (excluding `manifest.json` itself). Tool-private working state such as RugSnare's hidden `.rugsnare/` directory is intentionally excluded from both the artifact and manifest; the retained scan/diff JSON is the auditable result. The runner also records `environment.json` with the platform, Python/Node/npm versions, pinned Python SDK/client versions, and Redis server version. `manifest.json` includes a normalized `coverage_matrix` that distinguishes native checks from the custom oracle and lists the unsupported or unmeasured cases.

This fixture intentionally uses synthetic data and a test TokenVerifier. It
does not demonstrate a leak in Mistral, OpenAI, Anthropic, Microsoft, MCPJam,
RugSnare, Conformance, Redis, or the Python SDK. The private-scope assertion is a
positive control of the pinned SDK behavior, not proof that every client or
store implementation partitions private responses correctly. External
maintainer validation and a third-party controlled deployment remain separate
Phase 0 exit gates.
