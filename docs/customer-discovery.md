# Customer discovery and pilot

This document describes a **market-validation experiment**, not a product capability or a claim of customer adoption. MCP Release Check is an experimental Alpha. The purpose of this experiment is to learn whether teams have a recurring release-review problem that the current local snapshot comparator can help with.

## Positioning hypothesis

When a team updates an MCP server or integration, it may need to decide whether the new tool catalog still supports the tools and input contracts its application depends on.

MCP Release Check is intended to help answer a narrow question:

> Given two comparable, locally captured tool-catalog snapshots and a declared consumer profile, what compatibility conclusions are supported by the supplied evidence?

The project is not a live monitoring service, runtime conformance suite, security audit, or universal compatibility guarantee. Do not position it as a replacement for MCP Inspector or other ecosystem tools.

## Who to interview

Start with engineers or developer-experience teams who:

- Maintain an MCP server or a production MCP integration.
- Upgrade MCP servers or SDKs on a recurring basis.
- Own downstream tools or workflows that depend on specific tool names and input contracts.
- Can describe how they currently review compatibility before an upgrade.

A public MCP integration is a reason to ask for feedback, not proof that the organization has this problem or budget.

## Discovery questions

Ask about actual recent behavior before presenting a solution:

1. Tell me about the last MCP server or integration update you reviewed.
2. How did you decide whether the update affected your application?
3. Which evidence did you inspect: tool names, input schemas, examples, runtime behavior, or something else?
4. What was difficult, slow, or uncertain?
5. How often does this happen, and who owns the decision?
6. What do you use today, and what does it fail to answer?
7. Would a local report tied to a specific consumer profile change the decision? Why or why not?

Avoid leading questions such as “Would you use this tool?” A polite yes is not evidence of demand.

## Proposed pilot

The proposed **MCP Release Review Pilot** is a one-time, manually supported evaluation using only the capabilities available in the current Alpha.

Potential inputs, supplied by the participant:

- A baseline snapshot.
- A candidate snapshot.
- A consumer profile describing relevant required tools and concrete input examples.
- Non-sensitive capture-context metadata needed to determine comparability.

Potential deliverables:

- The generated comparison report.
- A short explanation of the verdict and the evidence supporting it.
- Explicit limitations and any next-evidence requests produced by the tool.
- A short debrief recording whether the report helped the participant make an upgrade decision.

The pilot does not include live server access, credential handling, production deployment, runtime guarantees, security auditing, or custom features. Do not request secrets, tokens, cookies, or private customer data. Use sanitized or synthetic captures where possible.

## Pricing experiment

A suggested initial price to test is **US$49 for one bounded review**. This is an experimental offer, not an established market rate or published product price.

Only present the paid offer after confirming that the participant has a concrete use case and understands the pilot scope. Record separately:

- Whether the participant recognizes the problem.
- Whether they provide usable evidence for an evaluation.
- Whether the report changes or informs a real decision.
- Whether they agree to pay the proposed amount.

Compliments, repository stars, and free trials are not paid-customer validation.

## Qualification and decision rules

Classify each conversation:

- **Problem confirmed:** the participant describes a recent, specific compatibility-review problem.
- **Workflow fit:** the participant can provide comparable local snapshots and a consumer profile.
- **Evaluation completed:** the current Alpha produces a report that the participant can interpret.
- **Payment signal:** the participant explicitly accepts a paid pilot or completes payment.
- **Not a fit:** the problem is primarily live monitoring, runtime conformance, authorization auditing, or another capability outside the current product boundary.

After five to ten relevant conversations, review the evidence before changing the roadmap. If the problem is not repeated, revise the target audience or stop the offer. Do not add product scope solely to satisfy one speculative request.

## Lightweight interview record

For each conversation, record only information the participant agrees to share:

| Field | What to capture |
|---|---|
| Organization / project | Public name or participant-approved label |
| Role | Relevant engineering or product role |
| Existing workflow | How upgrades are reviewed today |
| Recent example | A sanitized, concrete scenario |
| Pain point | Time, uncertainty, missed change, or none |
| Current alternative | Tools or manual process already used |
| Evidence available | Whether local snapshots and consumer context exist |
| Outcome | Problem confirmed, no fit, or unclear |
| Pilot interest | Declined, considering, or accepted |
| Follow-up | Agreed next step and date |

Do not publish participant names, private correspondence, captures, or customer details without explicit permission.

## Success criteria

Treat these as experiment thresholds, not product guarantees:

- At least three independent participants describe substantially the same problem.
- At least one participant completes a bounded evaluation using the current Alpha.
- At least one participant explicitly accepts the paid pilot.
- The participant can explain what decision the report helped them make.

If these signals do not appear, do not infer demand from general MCP ecosystem growth. Revisit the positioning and target user before investing in new features.

## Current status

No external customer, paid pilot, independent adoption, or production use is claimed by this document. Update this section only when there is verifiable evidence and permission to disclose it.
