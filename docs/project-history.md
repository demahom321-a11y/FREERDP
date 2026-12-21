# Project history and repository provenance

## Repository lineage

GitHub records this repository as created on **2025-11-16**. Its earlier identity was **FREERDP**, and the retained pre-refocus history contains a small RDP-oriented workflow and related hands-on engineering work.

That earlier work is part of the repository's engineering lineage. It had a practical, systems-oriented focus on building and validating a software workflow, which is thematically consistent with the engineering approach of the current project. Its implementation and problem domain were nevertheless RDP-specific. It was not an MCP implementation, MCP compatibility checker, client security adapter, or context-transition research project, and the current MCP components should not be represented as having been developed during that earlier period.

## Project refocus

On **2026-12-20**, the repository was deliberately refocused and renamed in purpose as **MCP Release Check**. The current project began as a research-driven engineering effort around two related but distinct questions:

1. How can an MCP tool-catalog release be compared without confusing a context change or incomplete capture with a server regression?
2. How can MCP clients and hosts reason about in-flight results when authorization, server identity, protocol revision, or tool-catalog context changes?

The first question produced the local, evidence-aware snapshot comparator and saved-capture importer. The second became a separate experimental lane for SDK behavior probes, context epochs, a Python SDK adapter, a same-host SQLite authority, and context-bound delivery. The earlier repository history is preserved as provenance; the timeline does not imply that current MCP code was mechanically derived from or already present in the RDP workflow.

## How to read the Git history

The repository's creation date and commits from before 2026-12-20 describe the earlier repository and its technical baseline. They are retained for provenance and continuity. They must not be interpreted as evidence that:

- MCP Release Check existed before 2026-12-20;
- the earlier RDP workflow implemented MCP functionality;
- the current research, experiments, results, or documentation existed at earlier commit dates;
- the project had earlier MCP releases, users, deployments, external contributors, or adoption.

The preserved history has not been rewritten to manufacture a new repository origin. The refocus date is stated explicitly so that repository age and current project age remain distinguishable.

## Current claims and evidence

MCP Release Check is an **unreleased 0.1.0 early alpha**. Its evidence ranges from static source inspection and synthetic fixtures to controlled local SDK/HTTP integration tests. Those levels are described separately in the relevant research and architecture documents. No production authorization guarantee, cross-tenant disclosure, public-server prevalence, or external adoption is claimed solely from local tests.

The [Governance](../GOVERNANCE.md), [Security Policy](../SECURITY.md), [Roadmap](roadmap.md), and [Release checklist](release-checklist.md) define how future claims and releases are reviewed.
