# MCP protocol context

## Current protocol baseline

At the time of this implementation, the official MCP versioning documentation identifies 2026-07-28 as the current protocol revision. It uses per-request metadata and a stateless protocol core. The legacy model, including an initialize handshake, applies to 2025-11-25 and earlier revisions.

A dual-era server can support both models. Therefore, two captures of the same server build can expose different observable behavior when one capture uses a legacy client/protocol context and the other uses the current revision.

Official references:

- [2026-07-28 specification announcement](https://blog.modelcontextprotocol.io/posts/2026-07-28/)
- [Versioning and compatibility](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning)
- [Tools: output schemas and structured content](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)

## How the analyzer treats revisions

The implementation recognizes the protocol revisions listed in its versioned registry. A mismatch between two recognized revisions is a comparability blocker. An unrecognized revision or malformed non-empty revision is preserved as context evidence and is not assumed to be compatible. A missing or malformed server build label is also retained so the report can explain why release attribution is unavailable.

This is intentionally conservative. The analyzer does not infer that a missing outputSchema or structuredContent field was removed by a server release when the protocol or client context differs.

## Avoid overgeneralization

The existence of a server-specific compatibility behavior is not proof that every MCP server exposes structured outputs only to clients using 2026-07-28. The project treats such cases as test fixtures that must cite the exact server version and observed capture context.

outputSchema is a declaration in the tool definition. structuredContent is a structured value in a tool result. A declaration change alone does not demonstrate a runtime output regression.
