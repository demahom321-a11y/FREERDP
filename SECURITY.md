# Security Policy

## Scope and components

MCP Release Check contains several components with different security boundaries. Security reports should identify the affected component and the boundary crossed.

### Offline release comparator and capture importer

The ordinary snapshot comparison and saved-capture import paths are local and read-only. They process user-supplied JSON snapshots, consumer profiles, schemas, and saved MCP Inspector artifacts. They do not connect to MCP servers, invoke declared tools, execute configuration commands, or fetch remote JSON Schema references. External schema references are rejected.

Inputs are untrusted. The implementation uses bounded document sizes and nesting, duplicate-key rejection, strict JSON parsing, schema-node and collection limits, and local reference resolution. These controls reduce parser and resource-exhaustion risk; they are not a guarantee against every malicious input or dependency vulnerability.

### Experimental client and context-transition components

The optional `mcp-adapter` extra integrates with the official Python MCP SDK pinned to `mcp==2.4.0`. Unlike the offline comparator, a host using this adapter can make network requests through the configured SDK client. The adapter currently fences high-level `tools/call` and `tools/list` paths and configured sampling, elicitation, and roots callbacks. It is not a general network proxy, complete MCP-method guard, OAuth validator, server-side authorization control, or production security gateway. The SDK middleware API is provisional.

The TypeScript context-transition lab is a pinned, local regression harness. It does not connect to a production server or identity provider. The in-memory Context Epoch Fence is process-local. The optional SQLite authority supports cooperating processes on one host and a local filesystem with reliable SQLite locking only; network filesystems and multi-host deployments are unsupported.

The optional `ContextBoundDeliveryDispatcher` consumes opaque delivery intents from the SQLite authority. A host supplies the protected payload resolver and the awaited transport-send callback. The dispatcher renews a per-fence gate while that send is active; context transitions fail fast while the gate remains active. A failed, cancelled, expired, or ambiguous send is classified as `unknown` and is never automatically replayed. The dispatcher cannot determine whether a remote recipient received bytes after an ambiguous failure, and it cannot undo a remote side effect. A host remains responsible for routing to the intended invocation and enforcing invocation/epoch checks at its final result-exposure boundary.

## Threat model and safe handling

- Treat snapshots, consumer profiles, captured JSON, schema definitions, tool results, server metadata, and external SDK responses as untrusted.
- Do not place access tokens, cookies, passwords, private keys, raw authorization claims, customer data, or sensitive production manifests in fixtures, issues, pull requests, or CI artifacts.
- Use synthetic or irreversibly sanitized data for reproductions and tests.
- Derive authorization fingerprints only from trusted host middleware. The library's HMAC helper does not validate tokens, establish identity, or make caller-supplied claims trustworthy.
- Use host-controlled HMAC keys of at least 256 bits. Never use an access token itself as a fingerprint or store raw authorization material in the fence database.
- Treat payload references as sensitive metadata unless they are demonstrably opaque. Store actual results in a host-controlled protected store; do not assume the SQLite queue protects the referenced payload.
- Do not put network I/O, arbitrary callbacks, or detached background writes inside a claimed synchronous commit boundary. For the async delivery dispatcher, the send callback must await the actual transport write and must not report success while a detached send continues.
- Do not interpret stale-result suppression as proof that a remote mutation did not execute. Reconcile ambiguous mutating outcomes through a provider idempotency key, authoritative read-back, or operator review.
- Do not treat local test success as evidence of a production exploit, cross-principal disclosure, or ecosystem-wide prevalence.

## Reporting a vulnerability

Please do not publish exploit details for an unpatched vulnerability in a public issue or pull request. Use GitHub's private vulnerability reporting feature for this repository when it is available. If private reporting is unavailable, contact the maintainer through the contact method listed on the GitHub profile and request a private reporting channel.

A useful report includes:

- A concise description of the affected component, trust boundary, and security impact.
- A minimal reproduction using synthetic data and the exact affected commit or release.
- Preconditions, configuration, SDK/dependency versions, and the observed versus expected behavior.
- Any suggested mitigation or workaround.

Do not attach real credentials, private customer manifests, sensitive logs, or personal data. Coordinate disclosure with the maintainer before publishing details. Reports about upstream MCP SDKs, servers, or services should also be sent to their respective security contacts.

## Security design commitments

- Keep the ordinary comparator and saved-capture importer local, bounded, and read-only.
- Keep network-capable adapter behavior explicit, optional, version-pinned, and separately tested.
- Reject external JSON Schema reference retrieval in the offline analysis path.
- Avoid credential collection, telemetry, and automatic artifact uploads in core analysis.
- Preserve source artifacts and provenance rather than silently rewriting inputs.
- Keep declared contract changes distinct from verified runtime behavior.
- State unsupported deployment modes and unresolved proof obligations in the relevant documentation.
