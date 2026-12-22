#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

OUT="${MCPRC_COMPARISON_OUT:-${RUNNER_TEMP:-/tmp}/phase0-competitor-comparison}"
HOST="${PHASE0_FIXTURE_HOST:-127.0.0.1}"
PORT="${PHASE0_FIXTURE_PORT:-8765}"
BASE_URL="http://${HOST}:${PORT}"
PUBLIC_URL="${BASE_URL}/conformance/mcp"
AUTH_URL="${BASE_URL}/auth/mcp"
TOKEN_A="${PHASE0_TOKEN_A:-phase0-tenant-a-token}"
TOKEN_B="${PHASE0_TOKEN_B:-phase0-tenant-b-token}"

mkdir -p "$OUT/conformance" "$OUT/mcpjam" "$OUT/rugsnare"
export PHASE0_FIXTURE_BASE_URL="$BASE_URL"
export PHASE0_AUTH_URL="$AUTH_URL"
export PHASE0_TOKEN_A="$TOKEN_A"
export PHASE0_TOKEN_B="$TOKEN_B"
export MCPRC_COMPARISON_OUT="$OUT"

python - "$OUT/environment.json" <<'PY'
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import redis

def version(command: list[str]) -> str:
    completed = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()

redis_client = redis.Redis.from_url(
    os.environ["MCPRC_REDIS_URL"],
    socket_connect_timeout=5,
)
redis_server_version = redis_client.info("server").get("redis_version")
environment = {
    "os": platform.platform(),
    "machine": platform.machine(),
    "python_version": platform.python_version(),
    "python_implementation": platform.python_implementation(),
    "node_version": version(["node", "--version"]),
    "npm_version": version(["npm", "--version"]),
    "mcp_python_sdk": importlib.metadata.version("mcp"),
    "redis_python_client": importlib.metadata.version("redis"),
    "redis_server": redis_server_version,
    "protocol_revision": "2026-07-28",
}
Path(sys.argv[1]).write_text(
    json.dumps(environment, indent=2, sort_keys=True) + "\\n",
    encoding="utf-8",
)
redis_client.close()
PY

python -m experiments.competitor_comparison.server --host "$HOST" --port "$PORT" \
  >"$OUT/server.stdout.log" 2>"$OUT/server.stderr.log" &
SERVER_PID=$!

cleanup() {
  kill "$SERVER_PID" 2>/dev/null || true
  wait "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT

ready=0
for attempt in $(seq 1 60); do
  if curl --silent --fail "$BASE_URL/healthz" >/dev/null; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  cat "$OUT/server.stderr.log" >&2 || true
  echo "The synthetic MCP comparison server did not become ready." >&2
  exit 1
fi

set +e
npx --yes @modelcontextprotocol/conformance@0.2.0 server \
  --url "$PUBLIC_URL" \
  --scenario caching \
  --spec-version 2026-07-28 \
  --output-dir "$OUT/conformance" \
  --verbose \
  >"$OUT/conformance/conformance.stdout.log" \
  2>"$OUT/conformance/conformance.stderr.log"
CONFORMANCE_STATUS=$?

npx --yes @mcpjam/cli@7.4.0 --no-telemetry conformance run \
  --suite protocol \
  --protocol-version 2026-07-28 \
  --check-id modern-cache-hint-coverage \
  --check-id modern-cache-hint-values-valid \
  --check-id modern-cache-scope-stable-across-pages \
  --url "$AUTH_URL" \
  --access-token "$TOKEN_A" \
  --reporter json-summary \
  >"$OUT/mcpjam/tenant-a.json" \
  2>"$OUT/mcpjam/tenant-a.stderr.log"
MCPJAM_A_STATUS=$?

npx --yes @mcpjam/cli@7.4.0 --no-telemetry conformance run \
  --suite protocol \
  --protocol-version 2026-07-28 \
  --check-id modern-cache-hint-coverage \
  --check-id modern-cache-hint-values-valid \
  --check-id modern-cache-scope-stable-across-pages \
  --url "$AUTH_URL" \
  --access-token "$TOKEN_B" \
  --reporter json-summary \
  >"$OUT/mcpjam/tenant-b.json" \
  2>"$OUT/mcpjam/tenant-b.stderr.log"
MCPJAM_B_STATUS=$?
set -e

pushd "$OUT/rugsnare" >/dev/null
set +e
npx --yes rugsnare@1.8.0 scan \
  --server phase0-comparison-fixture \
  --url "$AUTH_URL" \
  --header "Authorization: Bearer $TOKEN_A" \
  --json \
  >"scan-tenant-a.json" 2>"scan-tenant-a.stderr.log"
RUGSNARE_SCAN_STATUS=$?

npx --yes rugsnare@1.8.0 diff \
  --allow-unsigned-pins \
  --server phase0-comparison-fixture \
  --url "$AUTH_URL" \
  --header "Authorization: Bearer $TOKEN_B" \
  --json \
  >"diff-tenant-b.json" 2>"diff-tenant-b.stderr.log"
RUGSNARE_DIFF_STATUS=$?
set -e
popd >/dev/null

python -m experiments.competitor_comparison.capture_oracle

python - "$OUT/exit-codes.json" "$CONFORMANCE_STATUS" "$MCPJAM_A_STATUS" \
  "$MCPJAM_B_STATUS" "$RUGSNARE_SCAN_STATUS" "$RUGSNARE_DIFF_STATUS" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
names = ("conformance", "mcpjam_tenant_a", "mcpjam_tenant_b", "rugsnare_scan", "rugsnare_diff")
codes = {name: int(value) for name, value in zip(names, sys.argv[2:], strict=True)}
path.write_text(json.dumps(codes, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY

python scripts/summarize_phase0_competitor_comparison.py --results "$OUT"
