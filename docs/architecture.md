# Architecture

## Status

This document describes the intended architecture. The components below are planned and are not implemented in the initial scaffold.

## Processing model

```text
Input manifest / tool definition
              |
              v
       Safe file loader
              |
              v
     Normalized tool model
              |
      +-------+--------+
      |                |
      v                v
Schema rules      Metadata rules
      |                |
      +-------+--------+
              |
              v
       Finding aggregator
              |
      +-------+--------+
      |                |
      v                v
  JSON report       SARIF report
```

## Core boundaries

### Input layer

Accept explicit local files or standard input. Enforce file-size and nesting limits. Reject malformed JSON with a clear location-aware error. Treat all input as untrusted.

### Normalized model

Represent tool name, description, input schema, and optional annotations without discarding unknown fields. Preserve source paths so findings can identify their location.

### Rule engine

Rules should be pure functions over normalized input. Each rule has a stable identifier, severity, rationale, and remediation. A rule must not perform network access, execute a tool, or mutate the input.

### Reporting

Findings should be deterministic and machine-readable. Planned formats are JSON and SARIF, with a concise terminal summary.

## Non-goals

- Connecting to live MCP servers.
- Calling tools or prompts.
- Inferring actual runtime behavior from descriptions or annotations.
- Replacing the official MCP protocol conformance suite.
- Acting as a general-purpose MCP server vulnerability scanner.

## Planned milestones

1. Define the accepted manifest input format.
2. Implement bounded local parsing and JSON Schema validation.
3. Add annotation consistency checks with explicit caveats.
4. Add deterministic manifest comparison.
5. Add CLI and JSON/SARIF reporting.
6. Add a GitHub Action after the CLI contract stabilizes.
