# Contributing

Thank you for considering a contribution to MCP Release Check. By participating, you agree to follow the project [Code of Conduct](CODE_OF_CONDUCT.md).

## Development setup

- Python 3.11 or newer
- Git
- A virtual environment

    python -m venv .venv
    python -m pip install -e ".[dev]"
    ruff check .
    ruff format --check .
    pytest

## Project principles

- Keep the ordinary analysis path local and read-only.
- Never execute tools described by a snapshot.
- Never fetch remote JSON Schema references.
- Add tests for every verdict-changing behavior.
- Keep observations separate from conclusions.
- Document evidence limits and false-positive risks.
- Do not claim runtime behavior from declarations alone.
- Do not add telemetry, credential collection, or automatic uploads.

## Pull requests

A pull request should describe the problem, the evidence model affected, tests, documentation changes, and any change to the result semantics. Changes to verdict logic require regression tests for all three verdicts.

By contributing, you agree that your contributions are provided under the repository's MIT license.
