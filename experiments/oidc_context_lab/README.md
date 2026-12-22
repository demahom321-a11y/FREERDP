# Real OIDC Context and Epoch Assurance

**Status: experimental integration lab. Not a production authentication package.**

This lane takes the context-fencing tests one step closer to a real host deployment. It obtains signed access tokens from a local Keycloak identity provider, verifies them using the issuer's OIDC discovery document and JWKS, derives a non-secret MCP context binding, and exercises the existing SQLite epoch fence and recipient mailbox.

The lab is separate from the installable mcp-release-check package. It does not implement OAuth, OIDC, JWT cryptography, or a new identity provider. It demonstrates how a host can pass a context that has already been authenticated by an established identity stack into MCP Release Check.

## Pinned test components

| Component | Pin |
| --- | --- |
| Identity provider | quay.io/keycloak/keycloak:26.8.3 |
| JWT/JWKS verification library | PyJWT[crypto]==2.15.1 |
| MCP Python SDK adapter | mcp==2.4.0 |
| Protocol context | 2026-07-28 |
| Python | 3.12 |
| Test issuer | http://127.0.0.1:8080/realms/mcp-assurance |
| Resource audience | mcp-api |
| Accepted signing algorithm | RS256 |

The verifier reads OIDC discovery once, checks that the discovered issuer matches the configured issuer, and requires the JWKS endpoint to share the configured issuer origin. It uses PyJWT's PyJWKClient to resolve the signing key by kid, then validates the signature, algorithm allowlist, issuer, audience, expiry, issued-at time, subject, and authorized party. The code does not trust an unverified claim to choose an issuer or JWKS URL.

## Realm fixture

The realm/mcp-assurance-realm.json file imports two synthetic users and two confidential clients:

- mcp-test-client receives a hard-coded mcp-api audience and test-only tenant and policy-epoch attribute mappers.
- wrong-audience-client intentionally does not receive the mcp-api audience, providing a negative test.
- Alice belongs to tenant-a with policy epoch 7 and synthetic reader/writer realm roles.
- Bob belongs to tenant-b with policy epoch 9 and synthetic reader/admin realm roles.

The fixture enables Keycloak's direct access grant only to let the isolated CI workflow acquire tokens non-interactively. The credentials are public synthetic test data; never reuse them. This is not an endorsement of the Resource Owner Password Credentials grant for production applications. Production hosts should use the authorization flow appropriate to their client type, commonly Authorization Code with PKCE, and their established OIDC library.

Keycloak is run only in an ephemeral development-mode CI container. Do not copy this container command or its development settings into a production deployment.

## Tests

The real-provider lane currently has six scenario groups:

1. **Discovery and claims:** acquire real RS256 access tokens from Keycloak and verify the configured issuer, JWKS, audience, authorized party, tenant, policy epoch, OAuth scopes, and realm roles.
2. **Negative token cases:** reject a modified signature, the none algorithm, and a token issued to a client without the required resource audience.
3. **A → B → A context transition:** create and send a result under Alice's real OIDC-derived context, switch the same fence to Bob, return to Alice, then prove the original mailbox cannot release the old result at the advanced epoch.
4. **Active dispatch serialization:** while a delivery is in its protected dispatch phase, a valid context-switch request receives 409 context_transition_pending; the transition proceeds only after the send settles.
5. **Live policy epoch revocation:** the bearer token remains correctly signed and unexpired, but a separate host policy registry advances Alice's minimum epoch. The host rejects the old token before it can transition the fence.
6. **Missing authentication:** a request without a bearer token is rejected before the epoch state changes.

## What the real-provider test proves

A successful run proves that, for this pinned local Keycloak image and its issued tokens:

- The test host can authenticate a signed JWT against the issuer's discovery-published JWKS.
- The verifier rejects a token with a bad signature, disallowed algorithm, wrong audience, wrong issuer/client policy, or malformed required context.
- Verified issuer, subject, OAuth client, audience, tenant, effective scopes/roles, and policy epoch can be converted into a keyed ContextBinding.
- The existing recipient mailbox rejects an already-sent result after an A → B → A epoch transition.
- A host-owned live policy revision can reject a still-cryptographically-valid token from an earlier authorization epoch.

This is an integration result against a real test IdP, not merely a synthetic AuthInfo fixture. It is still not an external customer IdP or production deployment.

## Policy epoch is intentionally separate from JWT validity

JWT signature and claim validation establish that the issuer signed the token and that it is intended for the configured resource. They do not prove that the user's permissions have not changed since token issuance.

For that reason, the middleware compares the signed policy_epoch claim with a separate host-owned current policy epoch before changing the MCP fence. The lab uses an in-memory PolicyEpochRegistry for this authoritative comparison. A production deployment must replace that fixture with its real authorization policy store or revocation mechanism, define how it is updated, and handle its availability and consistency guarantees.

Do not treat a self-asserted or caller-supplied epoch as authoritative. The epoch must be derived from a trusted source that the caller cannot modify.

## Run locally

Start the ephemeral Keycloak test issuer:

    docker run --detach \
      --name mcp-oidc-keycloak \
      --publish 127.0.0.1:8080:8080 \
      --env KC_BOOTSTRAP_ADMIN_USERNAME=ci-admin \
      --env KC_BOOTSTRAP_ADMIN_PASSWORD=ci-admin-only-ephemeral \
      --volume "$PWD/experiments/oidc_context_lab/realm:/opt/keycloak/data/import:ro" \
      quay.io/keycloak/keycloak:26.8.3 \
      start-dev --import-realm

Install the project adapter and the pinned verifier:

    python -m pip install -e ".[dev,mcp-adapter]"
    python -m pip install "PyJWT[crypto]==2.15.1"

Wait until this discovery document returns the matching issuer:

    http://127.0.0.1:8080/realms/mcp-assurance/.well-known/openid-configuration

Run the integration tests:

    pytest -q -vv experiments/oidc_context_lab/test_real_oidc_epoch_transition.py

To emit the local evidence manifest, set GITHUB_WORKSPACE=$PWD and OIDC_EVIDENCE_OUT=/tmp/real-oidc-context-evidence.json before running:

    python experiments/oidc_context_lab/emit_evidence.py

Stop the test issuer when finished:

    docker rm --force mcp-oidc-keycloak

## Evidence and limitations

The CI manifest hashes the test helper, tests, realm fixture, evidence generator, and workflow. It records the Keycloak image tag, PyJWT version, issuer and JWKS URI, validation policy, test cases, and explicit limitations. It contains no access tokens, passwords, client secrets, or raw user claims.

The following remain outside this lane:

- No production identity provider, customer tenant, external network identity, or enterprise directory is connected.
- The host's current policy epoch registry is in-memory and has no independent database, cache invalidation protocol, or multi-region consistency.
- The example middleware is test-only and does not provide production key rotation operations, token revocation, OAuth login flows, rate limiting, key-compromise response, or full deployment hardening.
- SQLite and the recipient mailbox remain local/same-host components; this is not multi-host fencing.
- The lab does not establish a cross-tenant vulnerability, a weakness in Keycloak or MCP, prevalence, or exactly-once delivery.
- A passing CI run is scoped to the pinned source, image, fixtures, and test assumptions.

## Next validation gates

1. Replace the in-memory policy registry with a durable host policy revision source and test revocation/cache propagation.
2. Integrate with a production-style OIDC middleware used by an actual MCP host, without moving token verification into MCP Release Check itself.
3. Test key rotation and JWKS cache refresh with two overlapping signing keys.
4. Test client-specific audiences, issuer allowlists, audience arrays, token expiry, clock skew, missing claims, and claim type confusion.
5. Add multi-process delivery with a durable recipient mailbox and a separate worker process.
6. Have an independent security reviewer inspect the trust boundary and evidence bundle before expanding product claims.
