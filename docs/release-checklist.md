# Release checklist

Do not publish a release or create a version tag until the checklist below has been reviewed.

## Source and compatibility

- [ ] Update version in pyproject.toml.
- [ ] Update CHANGELOG.md with user-visible behavior and migration notes.
- [ ] Review snapshot schema changes and report semantics.
- [ ] Run the full CI matrix and composite-action smoke workflow.
- [ ] Build sdist and wheel; run twine check.
- [ ] Install the built wheel in a clean environment and run the CLI smoke check.
- [ ] Verify the package contents include the license, README, schema and runtime modules.
- [ ] Verify the Git working tree is clean.

## Evidence quality

- [ ] Attach the exact baseline/candidate test fixtures used for release validation.
- [ ] Confirm capture provenance and artifact digests.
- [ ] Confirm no capture contains credentials, tokens, cookies or private customer data.
- [ ] Re-run context mismatch, pagination, output-schema and consumer-input regression tests.
- [ ] Do not state that runtime behavior was validated from static schema declarations.

## Ecosystem validation

- [ ] Record the tested MCP Inspector CLI version.
- [x] Complete a reproducible Inspector capture/import/verdict test against the controlled local fixture.
- [x] Complete the pinned mcpward 1.3.0 behavioral comparison on that same fixture.
- [ ] Complete a public third-party server capture that another maintainer can reproduce.
- [ ] Preserve and review the uploaded evidence artifact, including the SHA-256 manifest.
- [ ] Record broader false-positive/false-negative findings; the current fixture experiment does not measure them.

## Publication

- [ ] Review SECURITY.md and private vulnerability reporting availability.
- [ ] Create a GitHub Release from the exact tested commit.
- [ ] Publish PyPI only after configuring trusted publishing or another reviewed credential-free release process.
- [ ] Verify the published artifacts and checksums from a clean environment.
- [ ] Announce the release without implying unaudited adoption or benchmark results.
