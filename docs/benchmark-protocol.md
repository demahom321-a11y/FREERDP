# Reproducible competitor comparison protocol

This document distinguishes source-level observations from controlled runtime evidence. The comparison below is a deterministic fixture experiment, not a broad benchmark and not a public-server assessment.

## Hypothesis

MCP Release Check should differ from a generic drift scanner by refusing release attribution when capture context is not comparable. Detecting an authorization mismatch is not unique: mcpward also detects it. The proposed distinction is the verdict policy after a mismatch.

## Source-level finding: mcpward

At the 2026-12-20 research snapshot, mcpward's `src/checks/drift.ts`:
1. loads the baseline;
2. captures the current surface;
3. compares authorization fingerprints;
4. emits a warning when both fingerprints exist and differ;
5. continues to invoke `diffSurfaces(baseline, current)`.

Its surface model records the negotiated protocol, server identity/version, target and auth context. The inspected `ServerSurface` type does not model a matching client SDK version/capability identity tuple.

Sources:
- [mcpward drift check](https://github.com/TsvetanG2/mcpward/blob/main/src/checks/drift.ts)
- [mcpward surface capture](https://github.com/TsvetanG2/mcpward/blob/main/src/surface/capture.ts)
- [mcpward surface types](https://github.com/TsvetanG2/mcpward/blob/main/src/surface/types.ts)

## Controlled runtime validation

<badge>Passed in the MCP Inspector E2E job</badge>

**Execution record**
- Date: 2026-12-20
- Repository commit under test: `25f8d925`
- GitHub Actions run: [50634675154](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/50634675154)
- Runtime: Node.js 24.22.1
- Capture client: MCP Inspector 2.20.0
- Comparator: mcpward 1.3.0
- Target: deterministic local stdio fixture exposing one read-only `search` tool
- Candidate change: adds a required integer `limit` input; the baseline consumer example omits it.

### MCP Release Check results

1. **Matched capture context:** baseline and candidate use the same server identity, Inspector client identity/capabilities, protocol era, transport and authorization fingerprint. The known consumer input passes the baseline schema and fails the candidate schema. The command returns `BREAKING` and the test asserts `MRC-COMPAT-003` at error level.
2. **Authorization-context mismatch:** the same schema regression is observed, but the authorization fingerprint differs. The command returns `INDETERMINATE`, includes `authorization_context_mismatch`, and retains the input regression as a warning rather than attributing it to the server release.

### mcpward 1.3.0 result on the same fixture

The integration script creates a baseline and then runs `mcpward diff` against the same candidate server fixture, with only the declared TOKEN environment value changed. It asserts:
- `drift/auth-context-mismatch` has status `warn`;
- `drift/breaking_schema_change` has status `fail`;
- the CLI exits with code 1 because the schema failure is still evaluated after the auth warning.

The successful CI step printed: “mcpward 1.3.0 warned on auth-context mismatch and continued the contract diff.” The test uses synthetic non-secret fixture values only.

### What this experiment proves, and what it does not

It proves one reproducible behavioral distinction: under an authorization-context mismatch, this MCP Release Check build withholds release attribution, while mcpward 1.3.0 continues its schema drift classification and reports the schema break.

It does **not** measure performance, false-positive rates, broad rule coverage, or the tools' behavior across unrelated servers. It does not prove that mcpward lacks features beyond the tested path, nor that MCP Release Check is generally superior. The test target is a controlled fixture, not a public third-party MCP server.

The CI workflow now preserves the synthetic captures, snapshots, JSON reports, mcpward lockfile/report, and a SHA-256 manifest as a short-retention artifact after a successful E2E run. The server config files containing dummy TOKEN values are deliberately excluded.

## Test matrix

| Case | Baseline / candidate | Expected MCP Release Check result | Evidence required |
|---|---|---|---|
| A: protocol mismatch | Same target; legacy vs modern protocol era | INDETERMINATE | Protocol mismatch blocker; no release attribution |
| B: authorization mismatch | Same build, different auth fingerprint; schema/input also differs | INDETERMINATE | Auth blocker; observed regression retained as non-attributable evidence |
| C: consumer input regression | Same protocol/client/transport/auth/capture layer; candidate rejects an example accepted by baseline | BREAKING | The actual consumer input and candidate JSON Schema validation result |
| D: incomplete catalog | Candidate tools/list response contains nextCursor and lacks a baseline tool | INDETERMINATE for removal | catalog_complete=false and no removal-as-break finding |
| E: identical evidence | Equivalent contexts and unchanged tools | NO_BREAK_FOUND | Snapshot digests and empty/unchanged diff |
| F: server capability delta | Initialize capabilities differ while only tools/list is compared | INDETERMINATE | MRC-CHANGE-003 explains the unanalysed capability surface |
| G: consumer dependency absent | A declared dependency is absent from both snapshots | INDETERMINATE | MRC-EVIDENCE-007 prevents a false no-break verdict |
| H: non-attributable removal | Required tool is absent from candidate but protocol/auth/client context differs | INDETERMINATE | MRC-EVIDENCE-008 preserves the observation without release attribution |

## Re-running the controlled experiment

Run the exact integration harness from the repository root:

    python -m pip install -e ".[dev]"
    node --version
    bash tests/integration/run_inspector_capture.sh

The script pins MCP Inspector 2.20.0 and mcpward 1.3.0. It uses only a local read-only fixture and synthetic environment values. The test itself asserts verdicts, rule IDs, levels and exit codes; a successful E2E step is the evidence record.

For modern protocol imports, the fixture writes a separate wire-metadata sidecar from the exact tools/list response it sends. This is necessary because the Inspector v2 CLI projects tools/list to a tools-only result and does not preserve the response-level cache fields. See [Inspector import](inspector-import.md).

## Remaining empirical work

- [ ] Capture at least one public third-party MCP server using a reviewed read-only context and a trusted raw-response metadata source.
- [ ] Have an independent MCP maintainer reproduce the capture and compare verdict.
- [ ] Build a larger corpus of changed/unchanged tools across multiple repositories.
- [ ] Record false positives, false negatives, performance and unsupported schema semantics.

Do not claim ecosystem superiority or universal compatibility until those gates are satisfied.
