import { createInterface } from "node:readline";
import { writeFileSync } from "node:fs";

const serverVersion = process.env.MCP_FIXTURE_VERSION ?? "1.0.0";
const breaking = process.env.MCP_FIXTURE_BREAKING === "1";

const searchTool = {
  name: "search",
  description: "Search a deterministic, read-only fixture dataset.",
  inputSchema: {
    type: "object",
    properties: {
      query: { type: "string", minLength: 1 },
      ...(breaking ? { limit: { type: "integer", minimum: 1 } } : {}),
    },
    required: breaking ? ["query", "limit"] : ["query"],
    additionalProperties: false,
  },
  annotations: {
    readOnlyHint: true,
    destructiveHint: false,
  },
};

function send(message) {
  process.stdout.write(JSON.stringify(message) + "\n");
}

function handleMessage(line) {
  let request;
  try {
    request = JSON.parse(line);
  } catch {
    return;
  }

  if (typeof request.method !== "string") {
    return;
  }

  if (request.method.startsWith("notifications/")) {
    return;
  }

  const metadata = request.params?._meta ?? {};
  const requestVersion = metadata["io.modelcontextprotocol/protocolVersion"];
  const allowLegacyClient = process.env.MCP_FIXTURE_ALLOW_LEGACY === "1";
  const isLegacyRequest = requestVersion === undefined || requestVersion === "2025-11-25";
  if (
    request.method !== "initialize" &&
    requestVersion !== "2026-07-28" &&
    !(allowLegacyClient && isLegacyRequest)
  ) {
    send({
      jsonrpc: "2.0",
      id: request.id,
      error: {
        code: -32022,
        message: "Unsupported protocol version",
        data: {
          supported: ["2026-07-28"],
          requested: requestVersion ?? null,
        },
      },
    });
    return;
  }

  if (request.method === "server/discover") {
    const discoveryContext = {
      clientInfo: metadata["io.modelcontextprotocol/clientInfo"] ?? null,
      clientCapabilities: metadata["io.modelcontextprotocol/clientCapabilities"] ?? {},
    };
    if (process.env.MCP_FIXTURE_DISCOVERY_OUT) {
      writeFileSync(
        process.env.MCP_FIXTURE_DISCOVERY_OUT,
        JSON.stringify(discoveryContext),
        "utf8",
      );
    }
    send({
      jsonrpc: "2.0",
      id: request.id,
      result: {
        resultType: "complete",
        supportedVersions: ["2026-07-28"],
        capabilities: { tools: {} },
        _meta: {
          "io.modelcontextprotocol/serverInfo": {
            name: "mcp-release-check-fixture",
            version: serverVersion,
          },
        },
        instructions: "Read-only fixture used for MCP Release Check integration tests.",
        ttlMs: 0,
        cacheScope: "public",
      },
    });
    return;
  }

  if (request.method === "initialize") {
    const requested = request.params?.protocolVersion;
    const protocolVersion =
      requested === "2025-11-25" ? requested : "2025-11-25";
    send({
      jsonrpc: "2.0",
      id: request.id,
      result: {
        protocolVersion,
        capabilities: { tools: {} },
        serverInfo: {
          name: "mcp-release-check-fixture",
          version: serverVersion,
        },
        instructions: "Read-only fixture used for MCP Release Check integration tests.",
      },
    });
    return;
  }

  if (request.method === "tools/list") {
    const toolsListResult = {
      resultType: "complete",
      tools: [searchTool],
      ttlMs: 0,
      cacheScope: "public",
    };
    if (process.env.MCP_FIXTURE_TOOLS_LIST_METADATA_OUT) {
      writeFileSync(
        process.env.MCP_FIXTURE_TOOLS_LIST_METADATA_OUT,
        JSON.stringify({
          resultType: toolsListResult.resultType,
          cacheScope: toolsListResult.cacheScope,
          ttlMs: toolsListResult.ttlMs,
          nextCursor: null,
        }),
        "utf8",
      );
    }
    send({
      jsonrpc: "2.0",
      id: request.id,
      result: toolsListResult,
    });
    return;
  }

  if (request.method === "ping") {
    send({ jsonrpc: "2.0", id: request.id, result: {} });
    return;
  }

  send({
    jsonrpc: "2.0",
    id: request.id,
    error: {
      code: -32601,
      message: "Method not found: " + request.method,
    },
  });
}

const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on("line", handleMessage);
