# MCP Tool Contract

**A local-first quality and change-analysis toolkit for Model Context Protocol (MCP) tool definitions.**

> **Project status: initial scaffold.** The analyzer, rule engine, CLI, and GitHub Action are not implemented yet. This repository is being repurposed on 2026-12-20; its earlier Git history belongs to a minimal, unrelated RDP workflow predecessor and is not evidence of prior MCP development or adoption.

MCP Tool Contract aims to help maintainers review the quality and compatibility of MCP tool definitions before they ship. It will focus on machine-readable tool schemas, annotation consistency, and meaningful changes between manifest revisions.

## Planned capabilities

- **Schema analysis:** validate tool input schemas and report actionable structural issues.
- **Annotation consistency:** review declared hints such as `readOnlyHint`, `destructiveHint`, `idempotentHint`, and `openWorldHint` without treating hints as proof of runtime behavior.
- **Manifest diffing:** identify additions, removals, and potentially breaking changes to tool contracts.
- **CI reporting:** produce deterministic JSON and SARIF reports suitable for code review.
- **Local-first operation:** inspect supplied files without executing tools or contacting MCP servers.

These are project goals, not features currently available.

## Design principles

1. **Static analysis first.** Never invoke an MCP tool as part of ordinary analysis.
2. **No false security guarantees.** Metadata is evidence about declarations, not proof of implementation behavior.
3. **Deterministic findings.** The same input and rule version should produce the same result.
4. **Actionable output.** Findings should identify the affected tool, JSON path, rule ID, severity, and remediation.
5. **Privacy by default.** Analysis should run locally. No telemetry or remote upload is planned.

## Planned development

The initial milestone is to define a stable input format, implement schema validation, and establish a rule model with tests. Annotation checks, manifest comparison, CLI output, and GitHub Action integration will follow as separately tested milestones.

See [docs/architecture.md](docs/architecture.md), [docs/rule-catalog.md](docs/rule-catalog.md), and [CONTRIBUTING.md](CONTRIBUTING.md).

## Development

Python 3.11 or newer is planned.

```bash
python -m venv .venv
# Activate the virtual environment, then:
python -m pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
```

The current scaffold only verifies package metadata. Analyzer functionality is not yet available.

## Project history

This repository was previously named `FREERDP` and contained a single GitHub Actions workflow for a temporary RDP runner. That workflow has been removed. The repository is being repurposed transparently; the MCP Tool Contract project begins on **2026-12-20**. The preserved Git history is historical provenance only.

## License

MIT. See [LICENSE](LICENSE).
