# Cross-SDK Streamable HTTP Context Transition Probe

**Status: experimental integration assurance.** This probe runs one deterministic context-transition scenario against the official MCP Python, TypeScript, and Rust clients. Each client connects over Streamable HTTP to the same local fixture and uses the same scenario document.

## Scenario

1. Reset the fixture to context epoch 1.
2. Connect an official client and read the current epoch.
3. Start the \`held_result\` MCP tool. The fixture captures epoch 1 and holds the response.
4. Advance the fixture to epoch 2 and release the pending tool call.
5. The client receives the completed result stamped with epoch 1. Its host/application-level guard compares that result with the current epoch and rejects it.
6. Call \`fresh_result\`. The fixture stamps it with epoch 2, and the same guard accepts it.

All three runners use the same \`scenario.json\`, the same fixture routes and tool names, and the same expected outcomes. The workflow pins the exact official SDK source commits and emits per-client records, source SHA-256 digests, and a combined manifest.

## Run locally

The fixture requires the official Python SDK and Uvicorn:

    python -m pip install -e /path/to/pinned/python-sdk
    python experiments/multi-sdk-context-transition/server.py --port 8765

In another terminal:

    export MCPRC_BASE_URL=http://127.0.0.1:8765
    export MCPRC_PYTHON_SDK_COMMIT=8472c8a24364fe3015cae5948de5f58904edd708
    python experiments/multi-sdk-context-transition/python_client.py \
      --output .cross-sdk-evidence/python.json

The TypeScript and Rust runners are integration-tested by the source-pinned GitHub Actions workflow. See \`.github/workflows/context-cross-sdk-assurance.yml\` for their exact install and run commands.

## What this establishes

A PASS establishes only that each tested SDK client completed the same Streamable HTTP request/response sequence and that the small host-side post-call guard in each runner rejected the stale epoch result while accepting a fresh one. It is not evidence that any of the three SDKs implements authorization-context fencing automatically.

## Limitations

- The fixture is synthetic, local-only, and does not authenticate users or verify OIDC tokens.
- The epoch guard is application/host logic surrounding the SDK call, not a feature supplied by the SDK.
- The test does not instrument production middleware, a gateway cache, or a real recipient mailbox.
- The held tool returns a stale result after the transition. No remote side-effect rollback is attempted or implied.
- The probe is not an MCP conformance suite and does not establish a vulnerability, cross-tenant disclosure, prevalence, or exactly-once delivery.
- It does not test concurrent SDK workers, durable Tasks, multi-host transactions, or production event delivery.
