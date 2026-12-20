# GitHub Action

MCP Release Check can run as a composite GitHub Action in a repository that stores baseline and candidate snapshots.

## Example

The repository includes a self-contained example at [examples/workflows/mcp-release-check.yml](../examples/workflows/mcp-release-check.yml).

The action requires Python 3.11 or newer. The calling workflow should configure Python before invoking it.

    - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
      with:
        python-version: "3.12"

    - uses: demahom321-a11y/mcp-tool-contract@<tag-or-commit>
      id: mcp-release-check
      with:
        baseline: contracts/baseline.json
        candidate: contracts/candidate.json
        consumer-profile: contracts/consumer.json
        fail-on: BREAKING

Pin the action to a reviewed release tag or commit SHA. The repository has not published a version tag yet, so do not copy a made-up version reference.

## Inputs

| Input | Required | Default | Description |
|---|---:|---|---|
| baseline | yes | — | Baseline snapshot path. |
| candidate | yes | — | Candidate snapshot path. |
| consumer-profile | no | empty | Consumer dependencies and input examples. |
| fail-on | no | INDETERMINATE | BREAKING, INDETERMINATE, or NEVER. |
| report-dir | no | mcp-release-check-results | Directory for JSON and SARIF reports. |

The default is INDETERMINATE: the workflow fails on either a proven breaking result or an indeterminate result. Set BREAKING to fail only on a proven break, or NEVER for report-only use. Prefer the strict default for release gates.

## Outputs

- verdict: BREAKING, NO_BREAK_FOUND, or INDETERMINATE.
- comparable: whether capture contexts were comparable.
- json-report: generated JSON report path.
- sarif-report: generated SARIF report path.

To publish SARIF to GitHub code scanning, grant security-events: write and add github/codeql-action/upload-sarif after the action. See the example workflow.

The action does not capture snapshots from servers. Supply snapshots produced and reviewed by your own capture process.
