# Contributing

Thank you for considering a contribution to MCP Release Check. Contributions should improve the quality of the evidence model, implementation, tests, or documentation without overstating what the tool can prove.

By participating, you agree to follow the project [Code of Conduct](CODE_OF_CONDUCT.md).

## Before opening an issue

- Search existing issues and pull requests for related work.
- For a reproducible defect, include the project version or commit and a minimal example using synthetic data.
- Do not post credentials, tokens, cookies, private customer manifests, or undisclosed vulnerability details in public issues.
- Use [SECURITY.md](SECURITY.md) for vulnerability reports.

## Development setup

Requirements:

- Python 3.11 or newer.
- Git.
- A virtual environment.

```bash
python -m venv .venv
# Activate the environment, then:
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
```

For a distribution check:

```bash
python -m build --sdist --wheel
python -m twine check dist/*
```

## Project principles

- Keep the ordinary analysis path local and read-only.
- Never execute tools described by a snapshot.
- Never fetch remote JSON Schema references.
- Add tests for every verdict-changing behavior.
- Keep observations separate from conclusions.
- Document evidence limits and false-positive risks.
- Do not claim runtime behavior from declarations alone.
- Preserve capture provenance and distinguish capture time from import time.
- Treat incomplete pagination as incomplete evidence, not proof of deletion.
- Do not add telemetry, credential collection, or automatic uploads.
- Keep generated reports deterministic where the interface promises determinism.

## Pull request expectations

A focused pull request should:

1. Explain the problem and why the change belongs in this project.
2. Describe the affected data model, rule, finding, or verdict semantics.
3. Include focused regression tests and relevant negative cases.
4. Update user-facing documentation and examples where behavior changes.
5. State what the tests do not establish, especially for runtime or production claims.
6. Avoid unrelated formatting or generated-file churn.

Before requesting review, verify:

- [ ] `pytest` passes.
- [ ] `ruff check .` passes.
- [ ] `ruff format --check .` passes.
- [ ] Distribution build and metadata checks pass when packaging is affected.
- [ ] Documentation and changelog are updated where appropriate.
- [ ] No secrets, private captures, or customer data are included.

Changes to verdict logic require regression coverage for all three verdicts: `BREAKING`, `NO_BREAK_FOUND`, and `INDETERMINATE`.

## Review and merge

Pull requests are reviewed for correctness, evidence quality, security boundaries, maintainability, and scope. The maintainer may request changes or defer work that lacks sufficient evidence.

Do not merge a change merely because CI is green. CI demonstrates only the checks that ran; it does not replace review of the claims and assumptions in the change.

## Licensing

By submitting a contribution, you agree that your contribution is provided under the repository's [MIT License](LICENSE). You retain copyright in your contribution, while granting the permissions stated in that license. No separate Contributor License Agreement is currently required.
