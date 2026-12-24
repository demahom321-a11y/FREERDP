# First compatibility review

This walkthrough runs the included synthetic example locally. It does not connect to an MCP server, execute tools, or require credentials.

## 1. Get the project

Clone the repository and enter its directory:

```bash
git clone https://github.com/demahom321-a11y/mcp-tool-contract.git
cd mcp-tool-contract
```

Create and activate a virtual environment.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install the project from the checkout:

```bash
python -m pip install .
```

Python 3.11 or newer is required.

## 2. Run the included comparison

From the repository root:

```bash
mcp-release-check compare \
  examples/baseline.snapshot.json \
  examples/candidate.snapshot.json \
  --consumer-profile examples/consumer-profile.json
```

The example represents a synthetic invoice service. The candidate adds a required `customer_id` input to the `create_invoice` tool. The consumer profile includes an existing input example without that field.

The example is designed to demonstrate a concrete breaking input-contract change for that declared consumer example. It does not establish anything about a real server or production integration.

## 3. Save machine-readable reports

JSON:

```bash
mcp-release-check compare \
  examples/baseline.snapshot.json \
  examples/candidate.snapshot.json \
  --consumer-profile examples/consumer-profile.json \
  --format json \
  --output review.json
```

SARIF 2.1:

```bash
mcp-release-check compare \
  examples/baseline.snapshot.json \
  examples/candidate.snapshot.json \
  --consumer-profile examples/consumer-profile.json \
  --format sarif \
  --output review.sarif
```

Keep generated reports out of source control unless they are intentionally sanitized fixtures. Real reports may disclose internal tool names, descriptions, schemas, or integration details.

## 4. Interpret the verdict

| Verdict | Interpretation |
|---|---|
| `BREAKING` | The supplied comparable evidence demonstrates a break for a declared consumer dependency or input example. |
| `NO_BREAK_FOUND` | No break was found within the supplied evidence and implemented analysis scope. This is not a universal compatibility guarantee. |
| `INDETERMINATE` | The evidence or context is insufficient for a supported conclusion. Review the report's evidence and next-evidence requests. |

Exit codes:

- `0`: `NO_BREAK_FOUND`
- `1`: `BREAKING`
- `2`: `INDETERMINATE` or invalid input

A CI job may treat non-zero exit codes as failure. Decide deliberately how your release process should handle `INDETERMINATE`; do not silently treat it as success.

## 5. Try your own snapshots

For a meaningful comparison, prepare:

1. A baseline snapshot captured from the earlier server release.
2. A candidate snapshot captured from the candidate release.
3. A consumer profile describing the tools and concrete input examples your application relies on.

The captures must describe comparable contexts. Keep protocol revision, client identity and capabilities, transport, effective authorization context, server identity, and capture layer consistent. Mark catalogs complete only when you have evidence that the full catalog was captured.

Start with sanitized or synthetic data. Do not commit credentials, access tokens, cookies, private customer data, or confidential production captures.

See the [Inspector import guide](inspector-import.md) for importing saved captures from the official MCP Inspector CLI. The live capture step is performed separately by the operator; MCP Release Check itself imports local files and does not connect to the server.

## Scope reminder

This is an experimental Alpha. The report is limited to the evidence supplied and the implemented analysis scope. MCP Release Check is not a live monitor, runtime conformance suite, security audit, or guarantee that runtime behavior matches declared schemas.
