# Importing MCP Inspector captures

MCP Release Check does not connect to servers or launch server commands. For live capture, it delegates protocol interaction to the official MCP Inspector CLI, then imports the two saved JSON outputs locally.

The Inspector CLI supports machine-readable JSON output for initialize and tools/list, and an explicit protocol-era setting. See the [official CLI documentation](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md).

## 1. Capture the server metadata and tool list

Use the same server target, configuration, transport, authorization profile, Inspector version, and protocol-era setting for both commands. The examples below request the modern 2026-07-28 protocol era.

For an HTTP server, use the official npm package entry point:

    npx @modelcontextprotocol/inspector --cli --server-url "$MCP_SERVER_URL" --transport http --protocol-era modern --method initialize --format json > inspector-initialize.json
    npx @modelcontextprotocol/inspector --cli --server-url "$MCP_SERVER_URL" --transport http --protocol-era modern --method tools/list --format json > inspector-tools.json

For a stdio server, pass the same reviewed command and arguments after --cli:

    npx @modelcontextprotocol/inspector --cli node build/index.js --protocol-era modern --method initialize --format json > inspector-initialize.json
    npx @modelcontextprotocol/inspector --cli node build/index.js --protocol-era modern --method tools/list --format json > inspector-tools.json

Inspector's --format json writes one JSON envelope to stdout; the importer accepts its result object. When the negotiated protocol is 2026-07-28, the importer requires resultType, cacheScope (public/private), and a non-negative integer ttlMs. Older protocol snapshots remain importable without those modern fields. The current importer supports stdio and Streamable HTTP (transport http). Legacy SSE transport is not yet supported by this adapter.

The two commands create separate Inspector connections. Keep the server build and all context dimensions stable between them. A stdio capture starts the supplied command; do not run an untrusted server command in a privileged environment.

Do not put access tokens in command-line arguments, saved JSON files, or this repository. Use the Inspector's supported secure configuration and stored-auth mechanisms. The two commands start separate Inspector connections, so only compare the resulting snapshots when the server build and capture context remained stable between them.

## 2. Import both saved outputs

    mcp-release-check import-inspector \
      inspector-tools.json \
      inspector-initialize.json \
      --server-identity "https://example.test/mcp" \
      --transport http \
      --client-version "YOUR_INSPECTOR_VERSION" \
      --client-name "inspector-cli" \
      --captured-at "2026-12-20T13:00:00Z" \
      --authorization-profile "production-read-only" \
      --authorization-fingerprint "sha256:YOUR_NON_SECRET_CONTEXT_FINGERPRINT" \
      --protocol-era modern \
      --output snapshots/release-1.0.0.json

The importer records:
- the server name/version, server-declared capabilities, and negotiated protocol revision reported by Inspector;
- the server identity and transport supplied by the operator;
- the Inspector client identity name/version and declared capabilities supplied to the importer;
- the authorization profile label and optional non-secret fingerprint;
- hashes of both source capture files, the source capture time when supplied, the separate import time, and the Inspector collector version (defaults to --client-version).

The importer does not store raw headers, OAuth tokens, cookies, or source JSON envelopes. Do not put secret material into the server identity, profile label, or fingerprint.

The client capability object defaults to empty and emits a warning. The client identity name defaults to inspector-cli; set --client-name to match the client identity advertised in discovery metadata. For modern protocol captures, obtain the actual clientCapabilities object from the discovery request or a trusted server-side capture rather than guessing it. The captured_at value is null unless the operator supplies --captured-at; imported_at is generated when the local import takes place and must not be mistaken for the original capture time. Server capabilities from initialize are retained separately in the snapshot; changes outside the tools surface are reported as an indeterminate analysis scope. Supply a JSON object explicitly when the Inspector run advertised additional capabilities:

    --client-capabilities-json '{"experimental": {"someCapability": true}}'

The object is an operator-supplied record of the client configuration. It is not proof of what the server actually observed.

## 3. Pagination and catalog completeness

The importer checks for nextCursor in the imported tools/list response. It also retains resultType, cacheScope, and ttlMs as capture evidence; changes to these fields are reported as INDETERMINATE because cache runtime behavior is not analyzed. When present, it marks the snapshot incomplete and warns that only one page was imported. It never infers that an omitted tool was deleted from an incomplete catalog.

The single-page Inspector importer intentionally does not follow cursors or make additional network requests. It keeps the catalog incomplete whenever nextCursor is present.

For a complete, auditable pagination chain, save the raw JSON-RPC request and response for every page, then use the separate offline importer:

    mcp-release-check import-tools-list-pages \
      captures/tools-list-pages/manifest.json \
      inspector-initialize.json \
      --server-identity "https://example.test/mcp" \
      --transport http \
      --client-name "my-mcp-client" \
      --client-version "1.4.2" \
      --authorization-profile "production-read-only" \
      --authorization-fingerprint "sha256:NON_SECRET_CONTEXT_FINGERPRINT" \
      --collector-version "capture-harness/1.0" \
      --protocol-era modern \
      --output snapshots/release-1.0.0.json

The manifest is a JSON object with format "mcp-release-check.tools-list-pages", schema_version 1, and an ordered pages array. Each entry names a request and response JSON file relative to the manifest directory:

    {
      "format": "mcp-release-check.tools-list-pages",
      "schema_version": 1,
      "pages": [
        {
          "request": "page-001-request.json",
          "response": "page-001-response.json"
        },
        {
          "request": "page-002-request.json",
          "response": "page-002-response.json"
        }
      ]
    }

Each request file must preserve the JSON-RPC 2.0 tools/list request, including its request id and params.cursor when requesting a later page. Each response file must preserve the matching JSON-RPC 2.0 response and complete result object, including tools, nextCursor, and the protocol's response metadata. The importer verifies request/response ids, the cursor chain, that the final page terminates, and that tool names do not repeat across pages. It rejects missing pages, inconsistent resultType/cacheScope, path traversal, reused files, and oversized bundles.

The importer stores page counts, tool counts, metadata and SHA-256 hashes for the manifest, requests, responses and page tool arrays. It never writes opaque cursor values into the snapshot. It uses the minimum ttlMs across pages as the aggregate freshness hint while retaining each page's actual ttlMs in page evidence. All page responses must use the same resultType and cacheScope. For 2026-07-28, every page must contain resultType, cacheScope and ttlMs.

The page importer is still offline. It does not send the requests, follow cursors, or validate that the server's underlying dataset remained unchanged while the pages were collected. Capture all pages under one server build, client, transport and effective authorization context, preferably within one session and short capture window. The request/response files are evidence supplied by the operator; their hashes establish byte integrity after capture, not the authenticity of the collector or the truth of the operator's context labels. The resulting capture layer is recorded as wire, so compare it with another wire capture rather than an Inspector SDK projection.

The importer accepts at most 128 pages, 5,000 tools and 8 MiB of aggregate manifest, initialize, request and response files. Each individual JSON document remains subject to the 2 MiB limit.

## 4. Compare releases

    mcp-release-check compare \
      snapshots/release-1.0.0.json \
      snapshots/release-1.1.0.json \
      --consumer-profile consumer-profile.json

An absent authorization fingerprint, unknown server build, malformed or unsupported protocol revision, or different client context will prevent release attribution and produce an INDETERMINATE result. That is intentional: add verified metadata and re-capture rather than overriding the evidence gate.

## Importer safety boundary

- The importer reads local files only.
- It does not execute the Inspector binary.
- It does not open network connections.
- It validates every imported tool schema as JSON Schema Draft 2020-12.
- External $ref and $dynamicRef retrieval remains disabled.
- Manifest paths must be relative, may not contain parent-directory traversal, and symlinks must resolve inside the manifest directory.
- Existing output files are not overwritten unless --force is explicitly supplied.

The test fixtures in tests/fixtures/inspector/ are synthetic protocol-shaped samples, not captures from a live third-party server. Inspector CLI requires a supported Node.js runtime; consult its current CLI README for the supported Node versions.
