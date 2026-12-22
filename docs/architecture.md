
# Architecture

## Product boundary

The release-comparison and saved-capture import pipeline is local, offline, and evidence-aware. It consumes saved MCP tool-catalog snapshots and Inspector JSON files; it does not connect to servers, launch commands, or execute tools. Separate experimental research lanes exercise pinned SDK behavior and provide optional client/context-fencing integrations. Those lanes have different trust boundaries and are not part of the ordinary offline comparator.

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


## Experimental client and context-transition lanes

The research components are intentionally separate from the snapshot verdict pipeline:

    Pinned SDK source + controlled harness
                    |
        Local transition scenario matrix
                    |
       Hashed evidence bundle + controls
                    |
         Offline evidence verifier

    Trusted host context middleware
                    |
       ContextBinding / HMAC fingerprints
                    |
       ContextEpochFence (in-memory)
                    |
       SQLiteContextEpochFence (same host)
                    |
       ContextFencedMCPClient / host dispatcher
                    |
          context-bound result release

The optional Python adapter wraps the official Python SDK pinned to `mcp==2.4.0`. It guards high-level `tools/call` and `tools/list` operations and configured MRTR callbacks. It disables the SDK response cache because cache hits bypass middleware. The middleware API is provisional, and unsupported extension paths are rejected. The adapter is not a complete MCP-method guard or an authorization provider.

The in-memory Context Epoch Fence is process-local. The optional SQLite authority persists epochs, leases, delivery intents, and active dispatch gates across cooperating processes on one host using a reliable local filesystem. It is not a multi-host consensus service.

### Delivery dispatch and its boundary

`ContextBoundDeliveryDispatcher` is a host-side consumer for the SQLite opaque-reference queue. It resolves a reference through a host-controlled protected result store, acquires a per-fence dispatch gate, and keeps that gate alive with a heartbeat while awaiting the host's send callback. A context transition during an active send fails fast with `ActiveDeliveryGateError`; it is not silently allowed to overtake the send. After a successful awaited send, the dispatcher settles the intent as `sent`. A timeout, cancellation, lost gate, or ambiguous send is settled as `unknown` and is never automatically replayed.

The send callback must await the real transport write and must not detach a background write. The host must handle a blocked context transition explicitly and must not activate a new identity until the prior send has settled or its gate has expired and been reconciled. This serializes cooperating host workers through the shared SQLite authority; it does not make the socket write part of the SQLite transaction.

The dispatcher passes the invocation ID and epoch to the host send callback. A host-framework-specific recipient mailbox must still enforce that identity at the final point where a result is exposed. That recipient-side integration is a separate roadmap item. None of these primitives rolls back remote effects or proves that a server did not execute an operation.

## Evidence and deployment boundaries

The default comparator remains offline. The optional SDK adapter is network-capable because it uses the host-configured MCP client. The TypeScript SDK lab remains a local pinned-source experiment. SQLite support is same-host only. No local test result should be promoted into a production authorization or cross-tenant security claim without an independently reproduced end-to-end test.

## Authorization context equivalence

The Context Equivalence Oracle compares trusted host-projected authorization facts independently from the epoch fence. Its default dimensions are issuer, subject, OAuth client, audiences, tenant, effective scopes, roles, and policy revision. Applications can add entitlements and authentication context when those affect authorization decisions.

The result is three-valued:

- EQUIVALENT: every configured dimension is present and equal.
- DIFFERENT: at least one known dimension differs.
- INDETERMINATE: no known difference exists, but one or more configured dimensions are unavailable.

This distinction is important because a missing scope claim must not silently become an explicitly empty scope set. A known mismatch remains decisive even if another field is unknown.

The oracle excludes credential material and token-lifetime metadata from the authorization projection. A token refresh can therefore remain equivalent when effective authorization is unchanged, while a scope reduction or policy revision change is different even for the same subject. Hosts remain responsible for token validation and authoritative policy freshness.

A host-keyed HMAC of the configured canonical dimensions can feed the authorization fingerprint in ContextBinding. Raw identity facts are not written to evidence output. Server identity, protocol revision, and tool-catalog fingerprints remain separate ContextBinding dimensions so that authorization, server, protocol, and catalog changes are not conflated.



## Boundary Trace evidence model

The experimental Boundary Trace links the authorization-context fingerprint, server identity, negotiated protocol revision, tool-catalog and optional tool-schema fingerprints to an opaque request ID, MCP method, transport, optional tool name, and optional request fingerprint. It records ordered cache/gateway, server-authorization, and final-recipient decisions. Its parser is allowlisted, bounded to three observations and 32 KiB, and rejects duplicate JSON keys or unexpected fields. It contains no token, raw claim, request parameter, prompt, or result body. `DELIVERED` requires an explicit allow at every stage; any denial is `DENIED`; missing or unknown observations are `INDETERMINATE`. Producers remain trusted inputs: the model does not instrument or authenticate them.
