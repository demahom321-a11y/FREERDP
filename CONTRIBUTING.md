# Contributing

Thank you for considering a contribution to MCP Tool Contract.

## Current status

The repository is at its initial scaffold stage. The first implementation milestone is schema-focused static analysis. Please open an issue before starting a large feature so scope and design can be discussed.

## Development setup

- Python 3.11 or newer
- Git
- A virtual environment

```bash
python -m venv .venv
python -m pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
```

## Contribution expectations

- Keep analysis local and read-only. Do not execute tools described by an input manifest.
- Add tests for every new rule, including valid and invalid examples.
- Prefer deterministic rules over heuristic judgments.
- Document rule IDs, severity, rationale, false-positive risks, and remediation.
- Do not add network calls, telemetry, credential collection, or automatic data uploads.
- Avoid claiming that metadata proves runtime safety.
- Keep changes focused and explain compatibility impact.

## Pull requests

A pull request should include:

1. The problem being solved and its impact.
2. Tests that cover expected behavior and edge cases.
3. Documentation for user-visible changes.
4. Any new or changed rule identifiers and severities.
5. A note about compatibility or migration implications.

By contributing, you agree that your contributions are provided under the repository's MIT license.
