# Context Equivalence Oracle

**Status: experimental, deterministic core component.**

The Context Equivalence Oracle answers a narrow question:

> Do two observations describe the same effective authorization context for the dimensions this host has declared security-relevant?

It is not an identity provider, token validator, authorization engine, or universal definition of user identity. The caller must provide facts obtained from trusted authentication and policy middleware.

## Why this exists

MCP is stateless at the protocol boundary, while a long-lived client, SDK cache, gateway, task, subscription, or result mailbox may retain state across requests. A stable subject alone is not enough to prove that the effective authorization is unchanged.

Two observations can have the same issuer and subject while differing in tenant, audience, effective scopes, roles, entitlements, authentication strength, or policy revision. Conversely, an access token may be rotated while every authorization-relevant fact remains unchanged.

The oracle separates these cases instead of treating every token refresh as a new security context or treating every same-subject request as equivalent.

## Model

AuthorizationContext is a typed projection of facts supplied by the host:

| Dimension | Default comparison | Purpose |
| --- | --- | --- |
| issuer | Required | Prevents identity collisions across issuers |
| subject | Required | Stable principal identifier within an issuer |
| oauth_client_id | Required | Binds the context to the client authorized to act |
| audiences | Required | Binds authorization to the intended resource |
| tenant | Required | Separates tenant-scoped permissions and data |
| effective_scopes | Required | Captures effective delegated permissions |
| roles | Required | Captures effective role grants |
| policy_revision | Required | Detects policy changes even when claims otherwise look stable |
| entitlements | Optional | Include application-specific grants when relevant |
| authentication_context | Optional | Include assurance / MFA context when it affects authorization |

The policy is configurable. An application must add every dimension that can change its access decisions. Omitting a relevant dimension can create false equivalence; requiring an unavailable dimension produces an indeterminate answer rather than silently treating it as empty.

## Three-valued comparison

| Result | Meaning |
| --- | --- |
| EQUIVALENT | All configured dimensions are present and equal after deterministic normalization |
| DIFFERENT | At least one configured dimension is known to differ |
| INDETERMINATE | No known difference exists, but at least one configured dimension is missing |

A known difference is decisive even if another field is unknown. This preserves useful evidence without pretending that the remaining context is complete.

For set-like dimensions (audiences, effective_scopes, roles, entitlements, and authentication_context), ordering and duplicate entries are normalized away. None means unknown. An empty tuple means the host observed an explicitly empty set. These are not interchangeable.

## Credential rotation semantics

Access tokens, refresh tokens, token identifiers (jti), issued-at times, and expiry times are intentionally not fields in AuthorizationContext.

A new token with the same issuer, subject, OAuth client, resource audiences, tenant, effective permissions, and policy revision can remain equivalent. A changed scope, role, tenant, audience, or policy revision is different even when the subject is unchanged.

This is a policy model, not an instruction to ignore token revocation or expiry. The host must validate every credential according to its identity system and check current authorization policy. A still-valid JWT can be stale for authorization after a permission change.

## Fingerprints

ContextEquivalenceOracle.fingerprint uses the project's existing domain-separated HMAC-SHA-256 helper to create a stable, non-reversible authorization-context fingerprint.

- Requires a host-held key of at least 256 bits.
- Refuses incomplete contexts.
- Exposes only the fingerprint as output, not raw claims.
- Does not store or log the context.
- Uses the selected policy dimensions and a versioned canonical document.
- Must use the same secret only among workers that intentionally share one fence authority.

A fingerprint establishes equality relative to the selected fields and secret. It does not authenticate the claims, prove that the host derived them correctly, or replace a monotonic server-side policy revision.

## Example

    from mcp_release_check.context_equivalence import (
        AuthorizationContext,
        ContextEquivalenceOracle,
        ContextEquivalenceStatus,
    )

    oracle = ContextEquivalenceOracle()

    before = AuthorizationContext(
        issuer="https://identity.example/",
        subject="user-7",
        oauth_client_id="mcp-host",
        audiences=("mcp-api",),
        tenant="tenant-a",
        effective_scopes=("reports:read", "tasks:read"),
        roles=("reader",),
        policy_revision=41,
    )

    refreshed = AuthorizationContext(
        issuer="https://identity.example/",
        subject="user-7",
        oauth_client_id="mcp-host",
        audiences=("mcp-api",),
        tenant="tenant-a",
        effective_scopes=("tasks:read", "reports:read"),
        roles=("reader",),
        policy_revision=41,
    )

    reduced = AuthorizationContext(
        issuer="https://identity.example/",
        subject="user-7",
        oauth_client_id="mcp-host",
        audiences=("mcp-api",),
        tenant="tenant-a",
        effective_scopes=("reports:read",),
        roles=("reader",),
        policy_revision=42,
    )

    assert oracle.compare(before, refreshed).status is ContextEquivalenceStatus.EQUIVALENT
    assert oracle.compare(before, reduced).status is ContextEquivalenceStatus.DIFFERENT

## Relationship to ContextBinding

The oracle can generate the authorization-context fingerprint used by ContextBinding. Server identity, protocol revision, and tool-catalog fingerprints remain separate dimensions. This is intentional: an authorization change, server replacement, protocol change, and catalog change have different causes and should remain distinguishable in evidence.

The Keycloak test lane uses verified RS256 claims to build an AuthorizationContext, then feeds the oracle's fingerprint into the existing SQLite epoch fence. It also checks that a scope reduction and policy-revision increase are both classified as a changed context.

## Security and evidence limits

- The oracle compares host-supplied facts; it does not verify tokens, issuer trust, signatures, tenant ownership, or policy freshness.
- The host must not construct an authorization context from model-generated or caller-controlled claims.
- The policy revision must come from an authoritative host-side policy source, not a value the caller can self-assert.
- Raw identity and permission values must not be copied into evidence reports. Record the dimension names and keyed fingerprints instead.
- EQUIVALENT means equivalent only under the configured dimensions. It is not a universal proof that two application requests are interchangeable.
- DIFFERENT is not itself a vulnerability. It is a signal that context-bound state must be re-evaluated, partitioned, invalidated, or fenced according to the host's policy.
