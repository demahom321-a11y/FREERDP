
# Architecture

## Product boundary

MCP Release Check is a local, offline, evidence-aware comparator for saved MCP tool-catalog snapshots. Its Inspector importer consumes two already-saved JSON files. Neither the comparison engine nor importer connects to servers, launches commands, executes tools, or claims runtime compatibility from declarations alone.

## Data flow

    Inspector initialize + tools/list JSON
              (captured separately)
                     |
             Local Inspector importer
                     |
         Source hashes + context provenance
                     |
       Baseline snapshot / Candidate snapshot
                     |
              Bounded JSON loader
                     |
        Schema and metadata validation
                     |
             Comparability gate
                     |
       +-------------+--------------+
       |                            |
 Catalog differences       Consumer input examples
       |                            |
       +-------------+--------------+
                     |
            Evidence aggregation
                     |
      BREAKING / NO_BREAK_FOUND / INDETERMINATE
                     |
               JSON / SARIF / text

## Snapshot model

A snapshot has a versioned local document format. Its context records server identity and build, protocol revision, client identity/version/capabilities, server-declared capabilities and instructions, transport, authorization profile, capture layer/completeness, capture time and import time.

Inspector imports retain hashes of the initialize and tools/list source files, collector version, requested protocol era, import timestamp, and the tools/list response metadata (`resultType`, `cacheScope`, `ttlMs`, and pagination cursor presence). The original capture timestamp is null unless the operator supplies a timezone-aware ISO 8601 value. Import time must never be treated as capture time. Modern protocol imports require the fields mandated by the 2026-07-28 tools/list result schema.

## Comparability gate

The current gate requires matching:

- server identity;
- protocol revision, known to this release;
- client name, version and declared capabilities;
- transport;
- capture layer;
- authorization profile ID and fingerprint.

The server build is expected to change between baseline and candidate. An unknown server build, malformed or unrecognized protocol revision, different client context, transport, capture layer or authorization fingerprint prevents release attribution.

Authorization profile IDs and fingerprints are user-supplied context labels. They do not prove the effective permissions granted by a server.

## Compatibility evidence

### Required tool removal

A removed tool is classified as breaking only when both catalogs are complete, contexts are comparable, and the consumer profile declares that tool as a dependency. If contexts differ, the absence is recorded as non-attributable evidence. If a dependency is absent from both observed catalogs, the report is indeterminate.

### Input-schema regression

The engine validates each supplied consumer input against both the baseline and candidate schemas. An input accepted by the baseline and rejected by the candidate is reproducible evidence for that input only. It does not prove that all valid input instances were covered.

### Output-schema changes

A changed or removed outputSchema is a declaration change, not proof that runtime outputs changed or that a consuming client broke.

### Server capabilities and instructions

Changes in server-declared capabilities or initialize instructions are reported as out-of-scope evidence and produce INDETERMINATE. This release focuses on tool catalogs and does not silently ignore these other surfaces.

## Three-valued decision

- BREAKING requires comparable context and concrete consumer-linked evidence.
- NO_BREAK_FOUND means no break was found within the supplied evidence and analysis scope.
- INDETERMINATE means context differs, evidence is incomplete, a dependency cannot be evaluated, or a change falls outside the analyzed surface. Changes to tools/list result classification or cache metadata are not silently ignored; they produce MRC-CHANGE-005 until their runtime client semantics are analyzed.

## Next evidence requests

Every report includes a deterministic `next_evidence` array. Requests are derived only from known blockers, findings, and evidence gaps. Each item states the trigger, the smallest useful additional observation, and its purpose. Examples include recapturing both releases under one protocol/client/authorization context, completing tools/list pagination, supplying a baseline-valid consumer input, or obtaining a separately controlled runtime observation for an output-schema change.

These requests are advisory collection instructions, not automated actions. The analyzer remains offline: it never opens a connection, executes a tool, reads credentials, or treats a requested observation as if it had already occurred. A request to collect runtime evidence does not expand the static comparison's proof claims.

## Resource and trust boundaries

- Maximum JSON document size: 2 MiB.
- Maximum JSON nesting depth: 64.
- Maximum JSON Schema nodes per schema: 10,000.
- Maximum tools per snapshot: 5,000.
- Maximum required tools per consumer profile: 5,000.
- Maximum consumer input examples per profile: 5,000.
- Duplicate JSON keys, non-standard constants and non-finite numbers are rejected.
- JSON Schema Draft 2020-12 is validated through the established jsonschema library.
- External schema references are rejected; local JSON Pointer and anchor references must resolve.
- No subprocesses, tool execution, sockets or automatic network lookups are part of the analyzer or Inspector importer. The separate Inspector CLI collection step is operator-run and outside this process.

## Experimental context-transition evidence

The optional context-transition lane is separate from the snapshot comparison pipeline:

    Pinned SDK source + external regression harness
                    |
          Local in-memory scenario matrix
                    |
       Source/harness hashes + observations
                    |
      Bounded context-transition JSON bundle
                    |
        Offline schema/provenance verifier
                    |
       OBSERVED_VIOLATION / NO_VIOLATION_OBSERVED
                    / INDETERMINATE

The first scenario tests whether a response-cache write captured before resetForReconnect() can still be accepted after reset. The matrix varies cache scope, server identity continuity, and whether a fresh value has already been written. A fresh-write control and an explicit-invalidation control are mandatory; missing matrix cases or failed controls produce INDETERMINATE, never a green result.

The verifier recomputes source hashes only when --source-root is supplied. Otherwise it records that hashes were declared but not recomputed. The run schema rejects undeclared fields and does not permit access tokens, raw authorization claims, or request payloads.

This experiment deliberately tests an internal SDK coordinator. It does not connect to a production server, implement a cache, prove an application-level authorization failure, or infer that a stale cache value was exposed to another principal. A full transport and application-authorization reproduction remains a roadmap item.


## Experimental Context Epoch Fence reference model

The fence is a separate integration-layer reference module. Trusted middleware creates a non-secret binding from authorization-context, server-identity, negotiated-protocol, and tool-catalog fingerprints. Every outbound operation captures a lease at the current monotonic epoch. A binding transition advances the epoch; the final local cache-write and result-delivery enqueue must pass an atomic commit_if_current operation.

    Trusted auth / server / catalog middleware
                      |
               ContextBinding
                      |
                ContextEpochFence
                      |
               begin_operation
                      |
               OperationLease
                      |
                MCP request
                      |
               response arrives
                      |
           +----------+----------+
           |                     |
       cache write          result delivery
           |                     |
           +---- commit_if_current
                      |
               allow / discard

The in-memory reference model demonstrates ABA resistance and serializes the check with the synchronous local commit callback. It is not a transport adapter: request-dispatch preflight does not make a later network send atomic with a context transition. Multi-worker deployments require a shared durable epoch/fence authority. A stale mutating operation must become outcome-unknown and be reconciled; the fence does not retry or undo remote effects. See [Context Epoch Fence](context-epoch-fence.md).
