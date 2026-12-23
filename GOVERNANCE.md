# Governance

## Project status and provenance

MCP Release Check is an early-alpha, research-driven open-source engineering project maintained initially by one maintainer. The current project began on 2026-12-20, when an existing repository was deliberately refocused on MCP release compatibility and client context-transition research.

The repository itself dates to 2025-11-16. Its retained earlier history contains a small, separate RDP-oriented workflow under the former FREERDP identity. That work is part of the repository's engineering lineage, not earlier development of MCP Release Check. The historical record must not be used to imply earlier MCP functionality, research results, releases, users, or adoption. See [Project history](docs/project-history.md).

The alpha has two distinct technical lanes:

1. **Release compatibility:** local, evidence-aware comparison of saved MCP tool-catalog snapshots and declared consumer dependencies.
2. **Context-transition research:** experimental probes, client-side fencing, and delivery primitives for testing stale-result behavior across changing authorization, server, protocol, and catalog contexts.

The lanes have different inputs, verdicts, threat models, and proof boundaries. Experimental results do not silently become release-comparator findings.

## Maintainer and decision authority

The repository owner, [@demahom321-a11y](https://github.com/demahom321-a11y), is the initial maintainer and is currently responsible for project scope, merge decisions, releases, compatibility policy, and security response.

Significant changes to architecture, verdict semantics, supported protocol revisions, dependencies, security boundaries, or release policy should be discussed in an issue or pull request and recorded in the resulting project history. A pull request is not accepted solely because CI is green; design rationale, evidence quality, and documented limitations are part of review.

## Research and claim integrity

Project statements must match the strength of the available evidence. Maintainers distinguish at least the following:

- source inspection or literature review;
- deterministic synthetic fixtures;
- unit tests and local integration tests;
- controlled comparisons against pinned third-party versions;
- independently reproduced behavior on public systems;
- production impact and demonstrated security consequences.

A result at one level must not be described as proof at a stronger level. Local SDK coordinator tests do not establish a production exploit, cross-tenant disclosure, prevalence, or ecosystem-wide behavior. A passing test suite does not establish production readiness. Competitor comparisons must identify versions, fixture boundaries, and unmeasured outcomes.

The project does not claim external adoption, independent maintainers, or user deployments unless there is verifiable evidence and permission to describe them. Research provenance, negative results, uncertainty, and known limitations should be retained rather than edited out.

## Contributions and community

Contributions are welcome under the process in [CONTRIBUTING.md](CONTRIBUTING.md). Contributors are expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md) and the [Security Policy](SECURITY.md). No external maintainers or governance committee are currently claimed. Governance may evolve through documented discussion if sustained independent participation develops.

## Releases and licensing

The project remains an unreleased 0.1.0 alpha. A green CI run alone is not a release authorization. Publication requires the gates in [docs/release-checklist.md](docs/release-checklist.md), including reproducible evidence, package validation, security review, and explicit release approval.

The project is distributed under the MIT License. Contributions are accepted under the same license as described in [CONTRIBUTING.md](CONTRIBUTING.md). Third-party components retain their own licenses and notices.
