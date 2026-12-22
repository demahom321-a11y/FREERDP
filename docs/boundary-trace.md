# Boundary Trace

**Status: experimental evidence model.** Boundary Trace correlates a single MCP request across the cache/gateway, server-authorization, and final-recipient boundaries. It is not middleware, an audit logger, a policy engine, or a claim that the observations are truthful merely because they are serialized.

## What it links

A trace contains four groups of metadata:

1. **Context binding:** host-keyed fingerprints for authorization context and server identity, the negotiated protocol revision, the tool-catalog fingerprint, and an optional tool-schema fingerprint.
2. **Request metadata:** an opaque request identifier, MCP method, transport, optional tool name, and optional fingerprint of the request. Parameters and result bodies are never stored.
3. **Boundary observations:** one ordered decision from the cache/gateway, the server authorization layer, and the final recipient.
4. **Derived status:** a status computed from the observations, never accepted as an independent caller assertion.

## Decision semantics

| Status | Meaning |
|---|---|
| `DELIVERED` | All three boundaries explicitly recorded `ALLOW`. |
| `DENIED` | At least one boundary explicitly recorded `DENY`. |
| `INDETERMINATE` | An observation is missing or unknown, so a safe end-to-end conclusion cannot be made. |

A missing server-authorization observation is not interpreted as authorization success. A cache hit is metadata about the path, not proof that the cached entry was authorized for the current context. A successful gateway decision is not proof that the server authorized the request. A successful server decision is not proof that the result reached the correct recipient.

Observations are unique per stage, ordered cache/gateway → server authorization → recipient, and carry monotonically increasing sequence values. The format is bounded to three observations and 32 KiB.

## Privacy and provenance

The model has no field for access tokens, refresh tokens, raw identity claims, cookies, request parameters, prompts, tool results, webhook secrets, or response bodies. It accepts only 64-character lowercase SHA-256 fingerprints for correlation fields. Callers should use host-keyed HMACs when fingerprinting predictable identity or authorization values.

Reason codes are short machine-readable identifiers, not free-form messages. Request IDs and trace IDs must be opaque identifiers and must not contain account names, email addresses, or other personal data. A fingerprint proves equality of bytes under the selected digest/HMAC procedure, not that the source observation was correct.

Serialization is deterministic and allowlisted. The parser rejects duplicate JSON keys, unknown fields, invalid digests, out-of-order observations, and a serialized status that disagrees with the derived status.

## Deliberate limits

- No automatic instrumentation of an MCP host, gateway, cache, SDK, or recipient is provided.
- No raw request/response data is retained, so this is not a full packet trace.
- A trace does not authenticate its producer or sign its evidence. External signing and provenance verification remain separate work.
- The model does not infer a vulnerability, cross-tenant exposure, exploitability, prevalence, or exactly-once delivery.
- A complete trace with all stages set to `ALLOW` records what its trusted producers asserted; it does not independently verify their policy decisions.
