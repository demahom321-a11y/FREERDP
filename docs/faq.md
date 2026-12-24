# Frequently asked questions

## What does MCP Release Check answer?

It compares two saved MCP tool-catalog snapshots and a declared consumer profile. It first evaluates whether the capture contexts are comparable, then analyzes the consumer-linked contract evidence within the implemented scope.

It is intended to help an operator review a proposed update. It does not decide whether a deployment is safe in every respect.

## Does it connect to my MCP server?

No. The comparison engine and importers operate on local files. The operator may use the official MCP Inspector CLI separately to collect data, then import the saved outputs. MCP Release Check does not itself connect to servers, execute tools, or acquire credentials.

## Is it an MCP security scanner or conformance suite?

No. It is not a live server scanner, runtime conformance suite, authorization auditor, production security gateway, or official MCP conformance program. Use tools designed for those purposes where those are the questions you need answered.

## What do the three verdicts mean?

- **BREAKING:** the comparable evidence demonstrates a break for a declared consumer dependency or a supplied input example.
- **NO_BREAK_FOUND:** no break was found within the supplied evidence and implemented analysis scope. This is not a universal compatibility guarantee.
- **INDETERMINATE:** the evidence, capture context, or implemented analysis scope does not support a reliable conclusion.

A result of `NO_BREAK_FOUND` does not prove that every consumer or runtime behavior remains compatible.

## Why can a comparison be INDETERMINATE?

Examples include incompatible capture contexts, incomplete tool catalogs, missing consumer examples for a relevant change, or observations outside the analyzer's supported scope. Inspect the report's findings and `next_evidence` requests. These requests describe evidence an operator may collect; they do not trigger automatic collection.

## What is a consumer profile?

A consumer profile records the tools an application declares it depends on and may include concrete input examples. These examples help evaluate whether particular inputs remain accepted by the candidate contract.

Completeness flags are declarations made by the profile author. They are not independently verified facts, and a finite set of examples cannot represent every possible runtime input.

## Does the tool validate runtime behavior?

No. It analyzes supplied declarations and capture evidence. It does not prove that a server's runtime behavior matches its declared schemas or that tool execution succeeds.

## Which Python versions are supported?

Python 3.11 or newer is required. The repository CI matrix is configured for Python 3.11 through 3.15. Consult the current CI results before relying on a particular environment.

## Can I use the GitHub Action?

Yes. The repository includes a composite Action that compares supplied snapshots and can emit JSON and SARIF reports. It does not capture snapshots from servers. Pin the Action to a reviewed commit SHA or a release tag once one is published. The project currently has no published version tag, so do not assume a tag exists.

See [the GitHub Action guide](github-action.md).

## Is the project stable or published on PyPI?

No. MCP Release Check is experimental Alpha version 0.1.0. Snapshot formats and finding semantics may change before 1.0. It has not been published to PyPI, and the project does not claim external adoption.

## What information should I avoid sharing?

Do not publish access tokens, credentials, cookies, private customer manifests, or sensitive production captures. For issues, use synthetic or sanitized reproductions. Reports may contain tool names, descriptions, schemas, and integration details, so review them before sharing.

## How do I report a bug or request a feature?

Search existing issues first, then open a GitHub issue with a minimal synthetic example and the relevant project version, Python version, operating system, and command. Do not post undisclosed security vulnerabilities publicly; follow [SECURITY.md](../SECURITY.md).

## Where can I learn the workflow?

Start with the README and the repository's [Inspector import guide](inspector-import.md). A separate beginner walkthrough is proposed in [PR #27](https://github.com/demahom321-a11y/mcp-tool-contract/pull/27) and is not part of the current main branch until that PR is reviewed and merged.
