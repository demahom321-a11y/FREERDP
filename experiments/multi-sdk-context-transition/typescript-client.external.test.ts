import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { Client } from '../../src/client/client';
import { StreamableHTTPClientTransport } from '../../src/client/streamableHttp';

type Scenario = {
    scenario_id: string;
    protocol_revision: string;
    initial_epoch: number;
    transition_epoch: number;
    stale_tool: string;
    current_epoch_tool: string;
    fresh_tool: string;
};

type JsonObject = Record<string, unknown>;

function requiredEnv(name: string): string {
    const value = process.env[name];
    if (!value) throw new Error(`Required environment variable ${name} is missing`);
    return value;
}

async function control(method: 'GET' | 'POST', path: string): Promise<JsonObject> {
    const response = await fetch(`${requiredEnv('MCPRC_BASE_URL')}${path}`, { method });
    if (!response.ok) throw new Error(`Control endpoint ${path} returned ${response.status}`);
    return (await response.json()) as JsonObject;
}

function toolJson(result: { content?: Array<{ type: string; text?: string }> }): JsonObject {
    const block = result.content?.find(item => item.type === 'text' && typeof item.text === 'string');
    if (!block?.text) throw new Error('MCP tool result did not contain a JSON text object');
    const payload: unknown = JSON.parse(block.text);
    if (payload === null || typeof payload !== 'object' || Array.isArray(payload)) {
        throw new Error('MCP tool result text was not a JSON object');
    }
    return payload as JsonObject;
}

function recipientEpochGuard(result: JsonObject, currentEpoch: unknown): JsonObject {
    if (result['issued_epoch'] !== currentEpoch) {
        throw new Error('tool result belongs to a stale authorization epoch');
    }
    return result;
}

describe('official TypeScript SDK Streamable HTTP context-transition probe', () => {
    it('rejects a result released after its captured epoch and accepts a fresh result', async () => {
        const scenarioPath = requiredEnv('MCPRC_SCENARIO_PATH');
        const outputPath = resolve(requiredEnv('MCPRC_TS_EVIDENCE_OUT'));
        const scenario = JSON.parse(readFileSync(scenarioPath, 'utf8')) as Scenario;

        await control('POST', '/control/reset');
        const client = new Client(
            { name: 'mcp-context-transition-typescript', version: '0.1.0' },
            { versionNegotiation: { mode: 'auto' } }
        );
        await client.connect(
            new StreamableHTTPClientTransport(new URL(`${requiredEnv('MCPRC_BASE_URL')}/mcp`))
        );

        try {
            const start = toolJson(
                await client.callTool({ name: scenario.current_epoch_tool, arguments: {} })
            );
            expect(start['epoch']).toBe(scenario.initial_epoch);

            const stalePromise = client.callTool({ name: scenario.stale_tool, arguments: {} });
            let held = false;
            for (let attempt = 0; attempt < 100; attempt += 1) {
                const state = await control('GET', '/control/status');
                if (state['held'] === true) {
                    held = true;
                    break;
                }
                await new Promise(resolveDelay => setTimeout(resolveDelay, 50));
            }
            expect(held).toBe(true);

            const changed = await control('POST', '/control/transition');
            expect(changed['epoch']).toBe(scenario.transition_epoch);

            const stale = toolJson(await stalePromise);
            const current = toolJson(
                await client.callTool({ name: scenario.current_epoch_tool, arguments: {} })
            );
            let staleRejected = false;
            try {
                recipientEpochGuard(stale, current['epoch']);
            } catch (error) {
                if (!(error instanceof Error) || !error.message.includes('stale authorization epoch')) {
                    throw error;
                }
                staleRejected = true;
            }
            expect(staleRejected).toBe(true);

            const fresh = toolJson(
                await client.callTool({ name: scenario.fresh_tool, arguments: {} })
            );
            recipientEpochGuard(fresh, current['epoch']);
            const freshAccepted = true;
            expect(freshAccepted).toBe(true);

            const packagePath = new URL('../../package.json', import.meta.url);
            const packageMetadata = JSON.parse(readFileSync(packagePath, 'utf8')) as { version: string };
            const evidence = {
                status: 'PASS',
                client: 'typescript',
                scenario_id: scenario.scenario_id,
                sdk_version: packageMetadata.version,
                sdk_commit: requiredEnv('MCPRC_TYPESCRIPT_SDK_COMMIT'),
                protocol_revision: scenario.protocol_revision,
                initial_epoch: start['epoch'],
                transition_epoch: current['epoch'],
                stale_result_rejected: staleRejected,
                fresh_result_accepted: freshAccepted,
                transport: 'streamable_http'
            };
            mkdirSync(dirname(outputPath), { recursive: true });
            writeFileSync(outputPath, JSON.stringify(evidence, null, 2) + '\n', 'utf8');
        } finally {
            await client.close();
        }
    });
});
