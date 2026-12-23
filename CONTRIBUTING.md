# Contributing

Thank you for considering a contribution to MCP Release Check. The project is early alpha and welcomes careful, reviewable contributions. By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Development requirements

- Python 3.11 or newer. CI currently checks the supported Python matrix through 3.15.
- Git and a virtual environment.
- Node.js/npm only for the TypeScript SDK context-transition experiment.

Install the core development dependencies:

```bash
python -m venv .venv
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
```

To run the optional Python SDK adapter and its integration tests, install the pinned extra as well:

```bash
python -m pip install -e ".[dev,mcp-adapter]"
pytest tests/test_context_fence.py tests/test_sqlite_fence.py tests/test_delivery.py tests/test_fingerprints.py
pytest adapter-tests/test_client_adapter.py
```

The Python adapter intentionally pins the official MCP SDK to `mcp==2.4.0` because its middleware API is provisional. Do not update that pin without reviewing the upstream API and source changes, adapting the fail-closed checks, and adding or updating integration tests.

## Project principles

- Keep the ordinary snapshot comparison and saved-capture import path local, bounded, and read-only.
- Never execute tools described by a snapshot or make live network requests from the offline comparator.
- Never fetch remote JSON Schema references in the offline analysis path.
- Treat all fixture and capture inputs as untrusted. Prefer synthetic data and keep credentials, cookies, raw claims, and private manifests out of the repository and CI artifacts.
- Add regression tests for every verdict-changing behavior and cover all affected verdict classes.
- Keep observations, derived interpretations, and security conclusions distinct.
- Document evidence provenance, supported configurations, false-positive risks, and negative results.
- Do not infer runtime behavior, authorization, exploitability, or ecosystem prevalence from declarations or local tests alone.
- Preserve fail-closed behavior when a context, lease, cursor chain, or evidence bundle is incomplete or ambiguous.
- Do not add telemetry, credential collection, hidden uploads, or implicit external service dependencies.

## Research and security claims

When a contribution adds a research result, identify the exact upstream version/commit, the source under test, harness version, controls, environment, and reproduction steps. Label synthetic fixtures and local integration tests as such. Do not claim novelty, production impact, cross-tenant disclosure, or superiority unless the corresponding independent evidence exists.

For context-fencing and delivery changes, explicitly test ambiguous outcomes, cancellation, stale leases, retry suppression, and the final recipient boundary. A result marked `unknown` must not be silently retried or described as unsent.

## Pull requests

A pull request should include:

1. The problem and the component/boundary affected.
2. The design decision and any alternatives considered.
3. Reproduction steps and test commands, including pinned dependency versions.
4. Evidence scope, limitations, and known failure modes.
5. User-facing documentation, changelog, schema, or migration updates as applicable.

Changes to snapshot formats, JSON schemas, verdict semantics, protocol registries, SDK pins, SQLite state, or security boundaries require explicit compatibility and migration notes. Keep changes focused and avoid mixing unrelated refactors with security-sensitive behavior.

Do not publish unpatched vulnerability details in public issues or pull requests. Follow [SECURITY.md](SECURITY.md) for private reporting.

## Licensing and third-party material

Contributions are accepted under the repository's MIT License. By submitting a contribution, you make it available under that license; you retain your copyright in your contribution. Do not submit code, documentation, fixtures, or data that you do not have the right to redistribute. Identify copied or adapted third-party material and preserve its required notices and license terms. Dependencies and upstream SDKs remain subject to their own licenses.

## Review and merge

CI is necessary but not sufficient for acceptance. Review considers correctness, security boundaries, reproducibility, maintainability, documentation quality, and whether the claims match the evidence. Maintainer approval is required before merge.
