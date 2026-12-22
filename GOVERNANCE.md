# Governance

## Current project stage

MCP Release Check is an early-stage, single-maintainer open-source project. The repository was repurposed on 2026-12-20 from an unrelated minimal RDP workflow repository. The prior Git history is retained for provenance and does not represent earlier MCP Release Check development, users, or adoption.

This document describes the current lightweight governance model. It is not a claim that a foundation, steering committee, or independent review board exists.

## Maintainer

The repository owner, [@demahom321-a11y](https://github.com/demahom321-a11y), is the initial maintainer and currently coordinates:

- Project scope and roadmap.
- Technical direction and compatibility semantics.
- Pull-request review and merge decisions.
- Versioning and publication.
- Security-report triage and coordinated disclosure.
- Community conduct enforcement.

The [CODEOWNERS](.github/CODEOWNERS) file identifies the current code owner.

## Decision-making

Routine implementation decisions may be made by the maintainer and documented in the relevant pull request.

Material changes should be discussed in an issue or design-focused pull request before implementation where practical. Examples include:

- Changes to snapshot or report schemas.
- Changes to verdict semantics or finding identifiers.
- New network, credential, telemetry, or execution behavior.
- Changes to supported protocol eras or compatibility guarantees.
- Changes to licensing or project governance.

Technical proposals should state the problem, alternatives considered, evidence, security implications, compatibility impact, and known limitations.

The maintainer makes the final decision while the project remains single-maintainer. Public discussion is welcome but does not itself constitute approval.

## Reviews and contributions

Contributions are evaluated on correctness, tests, evidence quality, security boundaries, maintainability, and alignment with project scope. CI results are necessary where applicable but do not replace technical review.

The project uses pull requests for changes to the protected default branch. The repository's active branch rules and required checks are authoritative for merge eligibility.

## Releases

A release should be created only after the applicable checks in [the release checklist](docs/release-checklist.md) pass and the release notes accurately describe behavior and limitations.

The current alpha status does not imply a support-period guarantee. Snapshot and report formats may change before 1.0.

## Security governance

Security vulnerabilities should be submitted through GitHub private vulnerability reporting as described in [SECURITY.md](SECURITY.md). The maintainer coordinates triage, fixes, and disclosure. No response-time or remediation-time guarantee is made.

## Changes to this policy

Governance changes should be proposed through a pull request and explained in its rationale. The maintainer will review and publish accepted changes.
