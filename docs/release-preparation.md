# Release preparation: MCP Release Check 0.1.0a1

**Preparation snapshot:** 2026-12-22  
**Proposed distribution version:** `0.1.0a1`  
**Proposed Git tag:** `v0.1.0a1`  
**Publication state:** NOT RELEASED.

This document prepares the first alpha release candidate. It is not approval to create a tag, GitHub Release, or PyPI upload. The candidate is on an unmerged, stacked review branch and must not be presented as a released artifact.

## 1. Version decision

The selected candidate is `0.1.0a1`:

- `pyproject.toml` declares `version = "0.1.0a1"`.
- `src/mcp_release_check/__init__.py` declares `__version__ = "0.1.0a1"`.
- `CHANGELOG.md` has the matching `0.1.0a1` heading.
- `README.md` labels the project as an unpublished 0.1.0a1 alpha candidate.

The `a1` suffix explicitly denotes an alpha pre-release, which is appropriate while snapshot semantics, context-transition assurance, and the cache-boundary components remain experimental. The project is not ready to declare a stable 0.1.0 release. Python packaging defines alpha versions using the `X.YaN` form and orders them before the corresponding final release. See the [Python Packaging version specifiers](https://packaging.python.org/en/latest/specifications/version-specifiers/#pre-releases).

The proposed tag is `v0.1.0a1`. Create it only after the full PR chain is merged, all release checks pass on the final merge commit, and the maintainers approve the exact commit.

## 2. Scope of the candidate notes

The changelog records the visible changes relevant to this candidate:

- Phase 0 public-variance and private-scope control fixture, including synthetic shared-Redis evidence.
- Comparison harness coverage using Conformance 0.2.0, MCPJam CLI 7.4.0, RugSnare 1.8.0 and the custom oracle.
- Redis response-cache hardening: an entry in the shared public arm requires an explicit `cacheScope=public` hint; tampered public metadata holding a non-public result is rejected as a miss; legacy results defaulting to private remain in the private arm.
- Loopback-only binding for the synthetic comparison MCP server.
- Context Epoch Fence re-entrancy protection, including nested commit regression coverage.
- Independent upstream cache-lifecycle use-case analysis and a consent-first external capture alternative.

The comparison uses synthetic identities, tokens, resource data and Redis keys. It does not show production data exposure or establish a vulnerability in Mistral Vibe, DeerFlow or another named product. The core product remains an offline evidence-aware MCP compatibility checker; the Redis adapter and Context Epoch Fence are experimental reference components, not production authentication or authorization middleware.

## 3. Required stacked merge sequence

The three active pull requests form a dependency chain:

1. **PR #7**: `feat/context-transition-assurance-final` into `main`.
2. **PR #22**: `feat/false-public-variance-phase0` into PR #7's branch.
3. **PR #24**: `feat/phase0-competitor-comparison` into PR #22's branch.

Merge in that order only after independent review and maintainer approval. Before PR #7 is made Ready, compare its base against the current `main` head and synchronize the branch if required. After each merge, re-check the child PR's base/head relationship and mergeability. Do not fast-forward or merge a child ahead of its parent.

At the preparation snapshot, the PRs are Draft and unmerged. They have not received the required independent human review of this repository's interpretation from two independent engineering teams. DeerFlow's upstream fix/review history is not a review of this repository's PRs. Mistral Vibe's project maintainer review remains outstanding. Keep all PRs Draft until those conditions and the final CI/security review are complete.

## 4. Build and artifact verification

The current CI workflow already builds an sdist and wheel, runs `twine check`, installs the built wheel in the job environment, and invokes `mcp-release-check --help` across the supported Python matrix. The final candidate must pass these checks on the exact merge commit that will be tagged.

Before publication, additionally retain and inspect:

- `dist/*.whl` and `dist/*.tar.gz` from the exact release commit.
- SHA-256 checksums for both distribution files.
- Package file listings proving the license, README, schema files, package modules and console entry point are present.
- A clean-environment installation and CLI smoke result.
- The full CI links and the source commit SHA.
- Any provenance/attestation produced by the selected build and publishing workflow.

Do not reuse the earlier Phase 0 comparison ZIP as if it were the alpha package artifact. It is a fixture-evidence artifact from its recorded historical commit.

## 5. PyPI publishing design

PyPI Trusted Publishing is the preferred publication method. It uses GitHub Actions OIDC to obtain short-lived publishing credentials rather than storing a long-lived PyPI API token in GitHub Secrets. The publisher must first be configured in the intended PyPI project's Publishing settings, with the exact repository owner, repository name and release workflow filename. See the [PyPI Trusted Publishing guide](https://docs.pypi.org/trusted-publishers/), [adding a publisher to an existing project](https://docs.pypi.org/trusted-publishers/adding-a-publisher/), and [publishing with a trusted publisher](https://docs.pypi.org/trusted-publishers/using-a-publisher/).

Recommended release-workflow design, to be implemented only after the PyPI project and maintainer permissions are confirmed:

- Dedicated `.github/workflows/release.yml`, triggered only by a protected `v*` tag.
- Separate build and publish jobs. Build the wheel and sdist once, retain them as an immutable workflow artifact, and publish those exact files.
- The publish job alone receives `permissions: id-token: write`.
- Use a dedicated protected GitHub environment named `pypi` with a required human reviewer.
- Publish with `pypa/gh-action-pypi-publish@release/v1` after the environment approval.
- Do not give the build, test, pull-request or comparison jobs OIDC publishing permission.
- Protect version tags so only authorized maintainers can create or move them.
- Verify published file hashes and provenance after upload.

The PyPI project name and its ownership/configuration have not been independently verified in this preparation. No release workflow has been activated and no Trusted Publisher is claimed to be configured. Do not add a fallback long-lived PyPI API token to repository secrets.

## 6. Tag and publication sequence

Once the PR chain is merged and all approvals are in place:

1. Confirm `main` equals the exact reviewed merge commit and has the expected release files.
2. Run the final CI matrix, packaging checks, tests, security checks and composite-action smoke on that commit.
3. Verify that `pyproject.toml`, `__version__`, README and changelog all say `0.1.0a1`.
4. Confirm the PyPI project identity and Trusted Publisher configuration.
5. Create annotated tag `v0.1.0a1` pointing to the exact approved commit.
6. Create a GitHub pre-release for that tag and attach the verified wheel, sdist and checksums.
7. Approve the protected `pypi` environment and publish the same distributions via Trusted Publishing.
8. Verify the PyPI files, hashes, installation and CLI smoke from a clean environment.

Do not retag or replace an uploaded version. If a candidate must change after publication, increment the pre-release number (for example `0.1.0a2`) and repeat the checks.

## 7. Current gate result

- Version selected and consistently recorded: **complete**.
- Changelog and release preparation notes: **complete**.
- Security boundary documentation: **complete**.
- PR security review: **in progress; final independent maintainer review outstanding**.
- Final CI on the current release-candidate head: **must be re-confirmed after the latest documentation and security changes**.
- PR readiness and merge: **blocked** until external review, final CI and approval.
- Git tag, GitHub Release and PyPI publication: **not performed**.

No tag has been created, no GitHub Release exists for this candidate, and no PyPI upload has been made.
