#!/usr/bin/env bash
set -euo pipefail

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

inspector_version="2.20.0"
protocol_era="modern"

capture() {
  local version="$1"
  local breaking="$2"
  local prefix="$3"

  local initialize_context="$tmp_dir/$prefix-initialize-client.json"
  local tools_context="$tmp_dir/$prefix-tools-client.json"

  npx --yes "@modelcontextprotocol/inspector@$inspector_version" \
    --cli \
    env "MCP_FIXTURE_VERSION=$version" "MCP_FIXTURE_BREAKING=$breaking" \
    "MCP_FIXTURE_DISCOVERY_OUT=$initialize_context" \
    node tests/integration/stdio_fixture.mjs \
    --protocol-era "$protocol_era" \
    --method initialize \
    --format json \
    --quiet > "$tmp_dir/$prefix-initialize.json"

  npx --yes "@modelcontextprotocol/inspector@$inspector_version" \
    --cli \
    env "MCP_FIXTURE_VERSION=$version" "MCP_FIXTURE_BREAKING=$breaking" \
    "MCP_FIXTURE_DISCOVERY_OUT=$tools_context" \
    node tests/integration/stdio_fixture.mjs \
    --protocol-era "$protocol_era" \
    --method tools/list \
    --format json \
    --quiet > "$tmp_dir/$prefix-tools.json"

  python - "$initialize_context" "$tools_context" "$tmp_dir/$prefix-client-context.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    initialize_context = json.load(handle)
with open(sys.argv[2], encoding="utf-8") as handle:
    tools_context = json.load(handle)
if initialize_context != tools_context:
    raise SystemExit("Inspector client context changed between initialize and tools/list captures")
if not isinstance(initialize_context.get("clientInfo"), dict):
    raise SystemExit("Inspector did not provide client identity in server/discover metadata")
if not isinstance(initialize_context.get("clientCapabilities"), dict):
    raise SystemExit("Inspector did not provide client capabilities in server/discover metadata")
with open(sys.argv[3], "w", encoding="utf-8") as handle:
    json.dump(initialize_context, handle, separators=(",", ":"))
PY

  client_name="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["clientInfo"]["name"])' "$tmp_dir/$prefix-client-context.json")"
  client_version="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["clientInfo"]["version"])' "$tmp_dir/$prefix-client-context.json")"
  client_capabilities="$(python -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1], encoding="utf-8"))["clientCapabilities"], separators=(",", ":")))' "$tmp_dir/$prefix-client-context.json")"

  if [[ "$client_version" != "$inspector_version" ]]; then
    echo "Expected Inspector client version $inspector_version; received $client_version." >&2
    exit 1
  fi

  mcp-release-check import-inspector \
    "$tmp_dir/$prefix-tools.json" \
    "$tmp_dir/$prefix-initialize.json" \
    --server-identity "fixture://mcp-release-check-ci" \
    --transport stdio \
    --client-version "$client_version" \
    --client-name "$client_name" \
    --inspector-version "$inspector_version" \
    --client-capabilities-json "$client_capabilities" \
    --authorization-profile "fixture-no-auth" \
    --authorization-fingerprint "sha256:fixture-no-auth-context" \
    --protocol-era "$protocol_era" \
    --captured-at "2026-12-20T00:00:00Z" \
    --output "$tmp_dir/$prefix.snapshot.json"
}

capture "1.0.0" "0" "baseline"
capture "1.1.0" "1" "candidate"

set +e
mcp-release-check compare \
  "$tmp_dir/baseline.snapshot.json" \
  "$tmp_dir/candidate.snapshot.json" \
  --consumer-profile tests/integration/consumer_profile.json \
  --format json \
  --output "$tmp_dir/report.json"
compare_status=$?
set -e

if [[ "$compare_status" -ne 1 ]]; then
  echo "Expected BREAKING exit code 1, received $compare_status." >&2
  cat "$tmp_dir/report.json" >&2
  exit 1
fi

python - "$tmp_dir/report.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    report = json.load(handle)

assert report["status"] == "BREAKING", report
assert report["comparable"] is True, report
finding = next(
    item for item in report["findings"]
    if item["rule_id"] == "MRC-COMPAT-003"
)
assert finding["level"] == "error", finding
assert finding["evidence"]["baseline_accepted"] is True, finding
assert finding["evidence"]["candidate_accepted"] is False, finding
print("Inspector-to-snapshot-to-release-verdict integration passed.")
PY
