# Reproducible competitor comparison protocol

This document separates source-level observations from executable benchmark results. No result below should be described as a completed comparative benchmark until the same controlled server artifacts have been run through both tools.

## Hypothesis

MCP Release Check should differ from a generic drift scanner by refusing release attribution when capture context is not comparable. The hypothesized differentiator is not the ability to detect an authorization mismatch; mcpward also detects this. It is the verdict policy after a mismatch.

## Source-level finding: mcpward

At the 2026-12-20 research snapshot, mcpward's `src/checks/drift.ts`:
1. loads its baseline;
2. captures the current server surface;
3. compares auth fingerprints;
4. emits a warning when both fingerprints exist and differ;
5. continues to invoke `diffSurfaces(baseline, current)`.

Its surface model records the negotiated protocol, server identity/version, target and auth context. The inspected `ServerSurface` type does not include a matching client SDK version/capability identity tuple.

This is a source audit, not an execution of mcpward. References:
- [drift.ts](https://github.com/TsvetanG2/mcpward/blob/main/src/checks/drift.ts)
- [capture.ts](https://github.com/TsvetanG2/mcpward/blob/main/src/surface/capture.ts)
- [types.ts](https://github.com/TsvetanG2/mcpward/blob/main/src/surface/types.ts)

## Test matrix

| Case | Baseline / candidate | Expected MCP Release Check result | Evidence required |
|---|---|---|---|
| A: protocol mismatch | Same target; legacy vs modern protocol era | INDETERMINATE | Protocol mismatch blocker; no release attribution |
| B: authorization mismatch | Same server build, different auth profile/fingerprint; a tool or schema appears different | INDETERMINATE | Auth mismatch blocker; observed diff kept as non-attributable |
| C: consumer input regression | Same protocol/client/transport/auth/capture layer; candidate rejects an example accepted by baseline | BREAKING | The actual consumer input and candidate JSON Schema validation error |
| D: incomplete catalog | Candidate tools/list response contains nextCursor and lacks a baseline tool | INDETERMINATE for removal | catalog_complete=false and no removal-as-break finding |
| E: identical evidence | Equivalent contexts and unchanged tools | NO_BREAK_FOUND | Snapshot digests and empty/unchanged diff |
| F: server capability delta | Server initialize capabilities differ while only tools/list is compared | INDETERMINATE | MRC-CHANGE-003 explains the unanalysed capability surface |
| G: consumer dependency absent | A declared dependency is absent from both snapshots | INDETERMINATE | MRC-EVIDENCE-007 prevents a false no-break verdict |
| H: non-attributable removal | A required tool is absent from candidate but protocol/auth/client context differs | INDETERMINATE | MRC-EVIDENCE-008 preserves the observation without release attribution |

## Running MCP Release Check cases

Run the regression tests locally:

    python -m pip install -e ".[dev]"
    pytest tests/test_engine.py tests/test_capture.py

For capture cases, use the same reviewed MCP Inspector CLI version and the same server target. Save separate initialize and tools/list JSON artifacts for each capture, import them with explicit context labels, and ensure the server build did not change between the two files.

## Running a fair mcpward comparison

A fair runtime comparison requires a controlled MCP fixture server and a pinned mcpward release. For each case:

1. Record the mcpward npm version, Git commit, Node version, MCP Inspector version, and fixture-server commit.
2. Start the fixture server under the specified protocol and authorization contexts.
3. Create the mcpward baseline in context A.
4. Run its drift check in context B without changing the server build.
5. Save the raw mcpward output and lockfile, not only the console summary.
6. Import the corresponding Inspector captures into MCP Release Check and save its JSON/SARIF output.
7. Compare whether each tool reports a warning, a break, or an indeterminate attribution. Do not equate different rule names or severities without explaining the mapping.

Do not run a security scanner against production servers or invoke tools that can mutate data as part of this benchmark. Use a disposable fixture server and read-only synthetic tools.

## Current status

- mcpward: source-level behavior inspected; not executed in this environment.
- MCP Inspector: CLI capture format inspected; importer has synthetic fixture tests.
- MCP Conformance: official version-aware wire-conformance framework inspected; not run against a live server in this environment.
- MCP Release Check: deterministic local regression cases are covered by unit tests. No third-party live-server capture or comparative runtime benchmark is claimed yet.

The project should not claim superiority or uniqueness until a maintainer completes the controlled runtime comparison above.


## Official Inspector CLI integration

The CI workflow runs a controlled local stdio server through the official MCP Inspector CLI (pinned to v2.20.0). It captures initialize and tools/list separately for two server versions, imports both outputs, and verifies that a consumer input accepted by the baseline is rejected by the candidate.

This is an executable integration test of Inspector output compatibility and the importer. It uses a synthetic local fixture, not a public third-party server, and is not the mcpward comparative benchmark.
