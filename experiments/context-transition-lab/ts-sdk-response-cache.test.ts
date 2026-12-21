/**
 * External regression probe for the official TypeScript SDK response-cache coordinator.
 *
 * The workflow copies this file into the pinned SDK checkout and runs it with the
 * SDK's own Vitest environment. It records observations instead of failing when
 * the upstream issue is fixed, so the same harness can report resolution later.
 */
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
    ClientResponseCache,
    InMemoryResponseCacheStore
} from '../../src/client/responseCache';

type Scope = 'private' | 'public';
type Marker = 'stale' | 'fresh' | 'missing';

function requiredEnv(name: string): string {
    const value = process.env[name];
    if (!value) {
        throw new Error(`Required environment variable ${name} is missing`);
    }
    return value;
}

function sha256(path: string): string {
    return createHash('sha256').update(readFileSync(path)).digest('hex');
}

async function readMarker(cache: ClientResponseCache): Promise<Marker> {
    const entry = await cache.read('tools/list');
    if (!entry) return 'missing';
    const value = entry.value as { tools?: Array<{ name?: string }> };
    const name = value.tools?.[0]?.name;
    if (name === 'stale' || name === 'fresh') return name;
    return 'missing';
}

describe('external context-transition assurance: reconnect stale writes', () => {
    it('records the eight-case cache coordinator matrix and its negative controls', async () => {
        const workspaceRoot = requiredEnv('MCPRC_WORKSPACE_ROOT');
        const upstreamRoot = requiredEnv('MCPRC_UPSTREAM_ROOT');
        const outputPath = requiredEnv('MCPRC_EVIDENCE_OUT');
        const sourceRelative = requiredEnv('MCPRC_SDK_SOURCE_PATH');
        const harnessRelative = requiredEnv('MCPRC_HARNESS_PATH');
        const sourceAbsolute = resolve(workspaceRoot, sourceRelative);
        const harnessAbsolute = resolve(workspaceRoot, harnessRelative);
        const packagePath = resolve(upstreamRoot, 'packages/client/package.json');
        const packageMetadata = JSON.parse(readFileSync(packagePath, 'utf8')) as {
            version: string;
        };
        const sourceCommit = requiredEnv('MCPRC_SOURCE_COMMIT');

        const cases = [];
        for (const scope of ['private', 'public'] as const satisfies readonly Scope[]) {
            for (const identityRelation of ['same', 'different'] as const) {
                for (const freshWriteBeforeStale of [false, true]) {
                    const serverBefore = 'fixture-server-a';
                    const serverAfter =
                        identityRelation === 'same' ? serverBefore : 'fixture-server-b';
                    const store = new InMemoryResponseCacheStore();
                    const cache = new ClientResponseCache(store, true, undefined, 'principal-a');

                    cache.setServerIdentity(serverBefore);
                    const preResetGeneration = cache.captureGeneration('tools/list');
                    cache.resetForReconnect();
                    cache.setServerIdentity(serverAfter);
                    const postResetGeneration = cache.captureGeneration('tools/list');
                    const freshness = {
                        expiresAt: Date.now() + 300_000,
                        scope
                    };

                    let freshWriteVisibleBeforeStale = false;
                    if (freshWriteBeforeStale) {
                        await cache.write(
                            'tools/list',
                            { tools: [{ name: 'fresh' }] },
                            postResetGeneration,
                            freshness
                        );
                        freshWriteVisibleBeforeStale = (await readMarker(cache)) === 'fresh';
                    }

                    await cache.write(
                        'tools/list',
                        { tools: [{ name: 'stale' }] },
                        preResetGeneration,
                        freshness
                    );
                    const valueAfterStaleWrite = await readMarker(cache);

                    cases.push({
                        case_id: `${scope}/${identityRelation}/${freshWriteBeforeStale ? 'fresh' : 'none'}`,
                        cache_scope: scope,
                        server_identity_relation: identityRelation,
                        fresh_write_before_stale: freshWriteBeforeStale,
                        pre_reset_generation: preResetGeneration,
                        post_reset_generation: postResetGeneration,
                        fresh_write_visible_before_stale: freshWriteVisibleBeforeStale,
                        value_after_stale_write: valueAfterStaleWrite
                    });
                }
            }
        }

        // Positive control: a write captured after reset remains readable.
        const freshStore = new InMemoryResponseCacheStore();
        const freshCache = new ClientResponseCache(freshStore, true, undefined, 'principal-a');
        freshCache.setServerIdentity('fixture-server-a');
        const freshGeneration = freshCache.captureGeneration('tools/list');
        await freshCache.write(
            'tools/list',
            { tools: [{ name: 'fresh' }] },
            freshGeneration,
            { expiresAt: Date.now() + 300_000, scope: 'private' }
        );
        const freshControl = {
            generation: freshGeneration,
            value_visible: (await readMarker(freshCache)) === 'fresh'
        };

        // Negative control: ordinary invalidation advances the generation and blocks
        // a write captured before that invalidation.
        const invalidationStore = new InMemoryResponseCacheStore();
        const invalidationCache = new ClientResponseCache(
            invalidationStore,
            true,
            undefined,
            'principal-a'
        );
        invalidationCache.setServerIdentity('fixture-server-a');
        const generationBefore = invalidationCache.captureGeneration('tools/list');
        await invalidationCache.evict('tools/list');
        const generationAfter = invalidationCache.captureGeneration('tools/list');
        await invalidationCache.write(
            'tools/list',
            { tools: [{ name: 'stale' }] },
            generationBefore,
            { expiresAt: Date.now() + 300_000, scope: 'private' }
        );
        const invalidationControl = {
            generation_before: generationBefore,
            generation_after: generationAfter,
            stale_value_visible: (await readMarker(invalidationCache)) === 'stale'
        };

        const bundle = {
            format: 'mcp-release-check.context-transition-run',
            schema_version: 1,
            scenario: 'reconnect-stale-write',
            capture_method: 'internal-coordinator-test',
            adapter: {
                package: '@modelcontextprotocol/client',
                version: packageMetadata.version,
                repository: 'https://github.com/modelcontextprotocol/typescript-sdk',
                source_commit: sourceCommit
            },
            source_artifacts: {
                sdk_source: {
                    path: sourceRelative,
                    sha256: sha256(sourceAbsolute)
                },
                harness: {
                    path: harnessRelative,
                    sha256: sha256(harnessAbsolute)
                }
            },
            cases,
            controls: {
                fresh_write: freshControl,
                invalidation: invalidationControl
            },
            limitations: [
                'Uses ClientResponseCache directly with the SDK in-memory response store.',
                'Exercises the coordinator boundary, not a full Streamable HTTP reconnect.',
                'Does not establish that an application exposed a cached value to another principal.',
                'Does not estimate ecosystem prevalence or classify a security vulnerability.'
            ]
        };

        mkdirSync(dirname(outputPath), { recursive: true });
        writeFileSync(outputPath, JSON.stringify(bundle, null, 2) + '\n', 'utf8');
        expect(cases).toHaveLength(8);
        expect(freshControl.value_visible).toBe(true);
        expect(invalidationControl.generation_after).toBeGreaterThan(
            invalidationControl.generation_before
        );
        expect(invalidationControl.stale_value_visible).toBe(false);
    });
});
