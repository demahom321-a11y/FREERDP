# Release checklist

Do not create a version tag, GitHub Release, or publish a package until this checklist is reviewed and the exact release commit is approved.

## Source and compatibility

- [x] Select the alpha candidate version: `0.1.0a1` in `pyproject.toml` and `src/mcp_release_check/__init__.py`.
- [x] Update `CHANGELOG.md` with the Phase 0 cache-scope, security-boundary, comparison and context-fence work.
- [x] Review the release diff for snapshot/report schema changes. This candidate adds experimental assurance and fixture code; it does not intentionally change the established snapshot schema or verdict identifiers.
- [ ] Run the final CI matrix and composite-action smoke on the exact, final PR #24 head after all source and release-documentation edits.
- [ ] Build sdist and wheel on that exact head and pass `twine check`.
- [ ] Install the built wheel in a clean environment and run the installed CLI smoke check.
- [ ] Inspect the actual wheel and sdist contents for the license, README, schema files, package modules, and console entry point.
- [ ] Verify the final release tree is clean and its source commit matches the tested CI commit.

## Evidence quality

- [x] Keep the synthetic baseline/candidate fixtures and controlled comparison procedure in the repository.
- [x] Preserve the earlier comparison artifact, environment metadata and SHA-256 manifest. The artifact records its own tested commit and must not be relabelled as evidence for a later head.
- [x] Document that all local comparison principals, bearer values, Redis keys and resource bodies are synthetic.
- [x] Add negative regression tests for Redis scope promotion, tampered cache metadata, legacy private defaults, loopback-only fixture binding and re-entrant context transitions.
- [ ] Re-run the context-mismatch, pagination, output-schema and consumer-input regression suites on the final release head.
- [ ] Record the exact MCP Inspector CLI version in the final retained release evidence.
- [x] Document the unmeasured areas and distinguish source audit, upstream report, local reproduction and product black-box testing.

## Ecosystem validation

- [x] Complete a reproducible Inspector capture/import/verdict test against the controlled local fixture.
- [x] Complete the pinned mcpward 1.3.0 behavioral comparison on that fixture.
- [x] Complete the Phase 0 synthetic Conformance, MCPJam and RugSnare comparison, including the private-scope control.
- [x] Record two independent upstream cache-lifecycle use cases and the gap beyond the selected native tools.
- [x] Adopt and document the consent-first Path B alternative for the Phase 0 technical-reproducibility gate. No third-party hosted server was contacted without written authorization.
- [ ] Obtain human engineering review of this repository's fixture and interpretation from at least two independent teams. Upstream fix history is not a review of this repository's PRs.
- [ ] Optional additional evidence: obtain written operator permission for a live public-server read-only capture and independent reproduction.

## Security and privacy

- [x] Review and expand `SECURITY.md` to describe the experimental Redis adapter, loopback-only fixture, Context Epoch Fence reference model, and external testing boundary.
- [x] Harden the shared Redis arm so only an explicit `cacheScope=public` result can enter it.
- [x] Restrict the synthetic comparison MCP server to IPv4/IPv6 loopback addresses.
- [x] Add a guard and regression coverage for context-fence callback re-entrancy, including nested commits.
- [ ] Verify GitHub private vulnerability reporting is enabled and reachable.
- [ ] Complete an independent human security review of PR #7, PR #22 and PR #24.
- [ ] Review GitHub Actions permissions, branch protection, release workflow permissions and PyPI publisher configuration before publication.
- [x] Check that the retained Phase 0 artifacts use synthetic data and do not contain raw tokens or customer data.
- [ ] Resolve or explicitly accept every outstanding finding before tag creation.

## Version and publication preparation

- [x] Select `0.1.0a1` as the proposed alpha pre-release version. Proposed Git tag: `v0.1.0a1`.
- [x] Update the package version, module `__version__`, README status and changelog consistently.
- [x] Prepare release notes and the publication procedure in `docs/release-preparation.md`.
- [ ] Confirm the PyPI project name is available or controlled by the intended maintainer account.
- [ ] Configure PyPI Trusted Publishing for the exact repository and dedicated release workflow.
- [ ] Configure a protected GitHub environment (recommended name: `pypi`) with an approval requirement.
- [ ] Merge the PR chain in the documented order: #7, then #22, then #24, after independent review and approval.
- [ ] Re-run all required checks on the final merged commit.
- [ ] Create tag `v0.1.0a1` from the exact approved and tested merge commit.
- [ ] Create the GitHub pre-release from that tag and attach the verified wheel, sdist and checksums.
- [ ] Publish to PyPI using Trusted Publishing only after the release approval.
- [ ] Verify the published version, file hashes, provenance and clean-environment installation.
- [ ] Announce the release without claiming production vulnerabilities, ecosystem-wide prevalence or unaudited adoption.

## Current decision

The `0.1.0a1` candidate metadata and release notes are prepared on the unmerged stacked PR branch. No Git tag, GitHub Release, PyPI publication, or release workflow activation has occurred. PRs remain Draft until the human review and final validation gates are complete.
