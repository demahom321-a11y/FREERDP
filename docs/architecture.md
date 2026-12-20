# Architecture

## Product boundary

MCP Release Check is a local, offline, evidence-aware comparator for saved MCP tool-catalog snapshots. Its Inspector importer consumes two already-saved JSON files. Neither the comparison engine nor importer connects to servers, launches commands, executes tools, or claims runtime compatibility from declarations alone.

## Data flow

    Baseline snapshot          Candidate snapshot
           |                           |
           +-------------+-------------+
                         |
                 Bounded JSON loader
                         |
            Schema and metadata validation
                         |
                 Context comparability
                         |
           +-------------+--------------+
           |                            |
     Catalog differences       Consumer input examples
           |                            |
           +-------------+--------------+
                         |
                Evidence aggregation
                         |
           BREAKING / NO_BREAK_FOUND /
                 INDETERMINATE
                         |
                  JSON / SARIF / text

## Snapshot model

A snapshot has a versioned local document format. Its context records server identity and build, protocol revision, client identity/version/capabilities, server-declared capabilities, transport, authorization profile, and capture layer/completeness. Its tools array records declared tool contracts.

The normalized representation retains the source document digest, server-declared capabilities, and tool definitions. Inspector imports also retain hashes of the initialize and tools/list source files, the collector version, protocol-era setting, and import timestamp. Findings identify the relevant tool and evidence fields. The current implementation does not build a persistent graph database.

## Comparability gate

The current gate requires matching:

- server identity;
- protocol revision, known to this release;
- client name, version, and declared capabilities;
- transport;
- capture layer;
- authorization profile ID and fingerprint.

The server build is expected to change between baseline and candidate. An unknown server build, malformed protocol revision, or unrecognized protocol revision prevents a release-level attribution. These values are retained as evidence gaps rather than rejected as malformed snapshot JSON. A catalog marked incomplete prevents conclusions about missing tools.

A matching authorization fingerprint is still only supplied evidence. It does not prove that the server granted identical effective permissions.

## Compatibility evidence

### Required tool removal

A removed tool is classified as breaking only when both catalogs are complete, the contexts are comparable, and the consumer profile declares that tool as a dependency.

### Input-schema regression

The engine validates each supplied consumer input against both the baseline and candidate input schemas. An input accepted by the baseline and rejected by the candidate is concrete, reproducible evidence for that input.

This is example-based analysis, not a proof that every possible input remains valid. If an input schema changes but no sufficiently declared consumer example corpus exists, the verdict remains indeterminate.

### Output-schema changes

A changed or removed outputSchema is reported as a declaration change. It is not treated as proof that runtime outputs changed or that a consuming client broke. Runtime output evidence is outside the first MVP.

## Three-valued decision

The result is BREAKING only when context is comparable and concrete breaking evidence exists. If a required tool is missing but the capture contexts differ, the report records the absence as non-attributable evidence rather than misclassifying it as a removal or an unused dependency. If a consumer dependency is absent from both snapshots, the report is INDETERMINATE. If capture contexts differ, evidence is incomplete, or a material change is not covered by consumer evidence, the result is INDETERMINATE. NO_BREAK_FOUND is limited to the analyzed scope.

## Resource and trust boundaries

- Maximum document size: 2 MiB.
- Maximum JSON nesting depth: 64.
- Duplicate JSON keys are rejected.
- JSON Schema Draft 2020-12 is validated with jsonschema.
- External schema references are rejected; analysis never retrieves remote references. Local JSON Pointer and anchor references must resolve within the supplied schema.
- Inputs are treated as untrusted data.
- No subprocesses, tool execution, sockets, or automatic network lookups are part of the analyzer or Inspector importer. The separate Inspector CLI collection step is operator-run and outside this process.


## Inspector capture adapter

MCP Inspector is an upstream capture client, not a dependency that this process launches. The operator runs its CLI separately and saves its initialize and tools/list JSON outputs. The local importer verifies the envelopes, records source-file hashes, marks paginated catalogs incomplete, then runs the ordinary snapshot validator.

This boundary intentionally avoids embedding an arbitrary stdio command launcher or a second MCP protocol client in the release comparator.


## Inspector capture adapter

MCP Inspector is an upstream capture client, not a dependency that this process launches. The operator runs its CLI separately and saves its initialize and tools/list JSON outputs. The local importer verifies the envelopes, records source-file hashes, marks paginated catalogs incomplete, then runs the ordinary snapshot validator.

This boundary intentionally avoids embedding an arbitrary stdio command launcher or a second MCP protocol client in the release comparator.
