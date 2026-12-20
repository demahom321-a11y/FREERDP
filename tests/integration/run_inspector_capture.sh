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
  local authorization_fingerprint="$4"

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
    "MCP_FIXTURE_TOOLS_LIST_METADATA_OUT=$tmp_dir/$prefix-tools-metadata.json" \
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
    --tools-list-metadata-json "$tmp_dir/$prefix-tools-metadata.json" \
    --client-version "$client_version" \
    --client-name "$client_name" \
    --inspector-version "$inspector_version" \
    --client-capabilities-json "$client_capabilities" \
    --authorization-profile "fixture-declared-context" \
    --authorization-fingerprint "$authorization_fingerprint" \
    --protocol-era "$protocol_era" \
    --captured-at "2026-12-20T00:00:00Z" \
    --output "$tmp_dir/$prefix.snapshot.json"
}

capture "1.0.0" "0" "baseline" "sha256:fixture-same-context"
capture "1.1.0" "1" "candidate" "sha256:fixture-same-context"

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

# A second pair deliberately changes only the declared authorization context while
# keeping the same server identity and client context. The candidate still contains
# the same reproducible input-schema regression.
capture "1.0.0" "0" "context-baseline" "sha256:fixture-context-a"
capture "1.1.0" "1" "context-candidate" "sha256:fixture-context-b"

set +e
mcp-release-check compare \
  "$tmp_dir/context-baseline.snapshot.json" \
  "$tmp_dir/context-candidate.snapshot.json" \
  --consumer-profile tests/integration/consumer_profile.json \
  --format json \
  --output "$tmp_dir/context-report.json"
context_status=$?
set -e

if [[ "$context_status" -ne 2 ]]; then
  echo "Expected INDETERMINATE exit code 2 for mismatched authorization context, received $context_status." >&2
  cat "$tmp_dir/context-report.json" >&2
  exit 1
fi

python - "$tmp_dir/context-report.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    report = json.load(handle)

assert report["status"] == "INDETERMINATE", report
assert report["comparable"] is False, report
assert "authorization_context_mismatch" in report["blockers"], report
finding = next(
    item for item in report["findings"]
    if item["rule_id"] == "MRC-COMPAT-003"
)
assert finding["level"] == "warning", finding
assert finding["evidence"]["baseline_accepted"] is True, finding
assert finding["evidence"]["candidate_accepted"] is False, finding
print("MCP Release Check correctly withheld attribution across authorization contexts.")
PY

# Run the pinned mcpward release against the exact same stdio fixture. It warns on
# changed auth fingerprints but continues the surface diff, which is the behavior
# this project's comparability gate is designed to make explicit.
mcpward_version="1.3.0"
cat > "$tmp_dir/mcpward-baseline.yaml" <<YAML
server:
  transport: stdio
  command: node
  args:
    - tests/integration/stdio_fixture.mjs
  env:
    MCP_FIXTURE_VERSION: "1.0.0"
    MCP_FIXTURE_BREAKING: "0"
    MCP_FIXTURE_ALLOW_LEGACY: "1"
    TOKEN: "fixture-token-a"
expect:
  protocol_version: "2025-11-25"
checks:
  drift:
    baseline: "$tmp_dir/mcpward.lock.json"
    fail_on: medium
YAML

npx --yes "mcpward@$mcpward_version" --config "$tmp_dir/mcpward-baseline.yaml" baseline

cat > "$tmp_dir/mcpward-candidate.yaml" <<YAML
server:
  transport: stdio
  command: node
  args:
    - tests/integration/stdio_fixture.mjs
  env:
    MCP_FIXTURE_VERSION: "1.1.0"
    MCP_FIXTURE_BREAKING: "1"
    MCP_FIXTURE_ALLOW_LEGACY: "1"
    TOKEN: "fixture-token-b"
expect:
  protocol_version: "2025-11-25"
checks:
  drift:
    baseline: "$tmp_dir/mcpward.lock.json"
    fail_on: medium
YAML

set +e
npx --yes "mcpward@$mcpward_version" \
  --config "$tmp_dir/mcpward-candidate.yaml" \
  --reporter json \
  --out "$tmp_dir/mcpward-report.json" \
  diff
mcpward_status=$?
set -e

if [[ "$mcpward_status" -ne 1 ]]; then
  echo "Expected mcpward to report the schema break with exit code 1, received $mcpward_status." >&2
  cat "$tmp_dir/mcpward-report.json" >&2 || true
  exit 1
fi

python - "$tmp_dir/mcpward-report.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    report = json.load(handle)

auth = next(
    item for item in report["results"]
    if item["id"] == "drift/auth-context-mismatch"
)
schema = next(
    item for item in report["results"]
    if item["id"] == "drift/breaking_schema_change"
)
assert auth["status"] == "warn", auth
assert schema["status"] == "fail", schema
print("mcpward 1.3.0 warned on auth-context mismatch and continued the contract diff.")
PY

# Preserve the reproducible evidence bundle outside the temporary workspace.
# The selected files contain only synthetic fixture data and redacted reports;
# server configuration files containing dummy TOKEN values are intentionally omitted.
if [[ -n "${MCPRC_ARTIFACT_DIR:-}" ]]; then
  mkdir -p "$MCPRC_ARTIFACT_DIR"
  evidence_files=(
    baseline-initialize.json
    baseline-tools.json
    baseline-tools-metadata.json
    baseline-client-context.json
    baseline.snapshot.json
    candidate-initialize.json
    candidate-tools.json
    candidate-tools-metadata.json
    candidate-client-context.json
    candidate.snapshot.json
    report.json
    context-baseline-initialize.json
    context-baseline-tools.json
    context-baseline-tools-metadata.json
    context-baseline-client-context.json
    context-baseline.snapshot.json
    context-candidate-initialize.json
    context-candidate-tools.json
    context-candidate-tools-metadata.json
    context-candidate-client-context.json
    context-candidate.snapshot.json
    context-report.json
    mcpward.lock.json
    mcpward-report.json
  )

  for file in "${evidence_files[@]}"; do
    test -s "$tmp_dir/$file"
    cp "$tmp_dir/$file" "$MCPRC_ARTIFACT_DIR/$file"
  done

  if grep -Fq "fixture-token-" \
    "$MCPRC_ARTIFACT_DIR/mcpward.lock.json" \
    "$MCPRC_ARTIFACT_DIR/mcpward-report.json"; then
    echo "A fixture credential value appeared in a report artifact; refusing to publish it." >&2
    exit 1
  fi

  python - "$MCPRC_ARTIFACT_DIR" <<'PY'
import hashlib
import json
import pathlib
import sys

directory = pathlib.Path(sys.argv[1])
files = sorted(path for path in directory.iterdir() if path.is_file())
baseline = json.loads((directory / "report.json").read_text(encoding="utf-8"))
context = json.loads((directory / "context-report.json").read_text(encoding="utf-8"))
mcpward = json.loads((directory / "mcpward-report.json").read_text(encoding="utf-8"))

manifest = {
    "evidence_bundle_version": 1,
    "inspector_version": "2.20.0",
    "mcpward_version": "1.3.0",
    "node_version": "24.22.1",
    "mcp_release_check_version": "0.1.0",
    "matched_context_verdict": baseline["status"],
    "mismatched_authorization_verdict": context["status"],
    "mcpward_result_statuses": {
        item["id"]: item["status"] for item in mcpward["results"]
        if item["id"] in {
            "drift/auth-context-mismatch",
            "drift/breaking_schema_change",
        }
    },
    "artifacts": {
        path.name: {
            "size": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in files
    },
}
(directory / "manifest.json").write_text(
    json.dumps(manifest, indent=2, sort_keys=True) + "\\n",
    encoding="utf-8",
)
PY
fi
