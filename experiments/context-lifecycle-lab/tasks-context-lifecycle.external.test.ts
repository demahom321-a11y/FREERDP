/**
 * Source-pinned Tasks lifecycle assurance for the official TypeScript MCP SDK.
 *
 * These tests exercise the SDK's real TasksExtension and InMemoryTaskStore
 * with host-supplied AuthInfo. The AuthInfo objects are synthetic fixtures:
 * this is a principal-binding contract test, not an OAuth/JWT verification test.
 */
import { createHmac } from 'node:crypto';

import type { AuthInfo, JSONRPCRequest, MessageClassification, ServerContext } from '@modelcontextprotocol/core-internal';
import {
    CLIENT_CAPABILITIES_META_KEY,
    CLIENT_INFO_META_KEY,
    PROTOCOL_VERSION_META_KEY,
    ProtocolError,
    ProtocolErrorCode,
    setNegotiatedProtocolVersion
} from '@modelcontextprotocol/core-internal';
import { afterEach, describe, expect, it } from 'vitest';
import * as z from 'zod/v4';

import { InMemoryTaskStore, TASKS_EXTENSION_ID, TasksExtension } from '../../../src/ext/tasks/index';
import { invoke } from '../../../src/server/invoke';
import { McpServer } from '../../../src/server/mcp';

const MODERN = '2026-07-28';
const TEST_CONTEXT_HMAC_KEY = Buffer.from('mcp-context-lifecycle-test-key-2026-12-22');
const CLASSIFICATION: MessageClassification = { era: 'modern', revision: MODERN };
const INFO = { name: 'context-lifecycle-assurance', version: '0.1.0' };

interface TrustedContextFixture {
    issuer: string;
    subject: string;
    audience: string;
    tenant: string;
    scopes: string[];
    policyEpoch: number;
}

const contextA: TrustedContextFixture = {
    issuer: 'https://identity.example.test/',
    subject: 'user-42',
    audience: 'mcp-api',
    tenant: 'tenant-a',
    scopes: ['reports:read', 'tasks:read', 'tasks:write'],
    policyEpoch: 7
};

function authInfo(context: TrustedContextFixture, clientId = 'shared-mcp-client'): AuthInfo {
    return {
        token: 'synthetic-fixture-only-not-a-credential',
        clientId,
        scopes: [...context.scopes],
        extra: {
            iss: context.issuer,
            sub: context.subject,
            aud: context.audience,
            tenant: context.tenant,
            policy_epoch: context.policyEpoch
        }
    };
}

/**
 * This is the host's principal projection, not token verification.
 * It binds task access to the exact trusted authorization context, including
 * issuer, audience, tenant, effective scopes and a monotonic policy epoch.
 * Only a keyed digest is passed to the SDK store; raw claims and credentials are not.
 */
function principalForAuthInfo(identity: AuthInfo): string {
    const extra = identity.extra ?? {};
    const issuer = extra['iss'];
    const subject = extra['sub'];
    const audience = extra['aud'];
    const tenant = extra['tenant'];
    const policyEpoch = extra['policy_epoch'];

    if (
        typeof issuer !== 'string' ||
        issuer.length === 0 ||
        (typeof subject !== 'string' && typeof subject !== 'number') ||
        (typeof audience !== 'string' && !(Array.isArray(audience) && audience.every(value => typeof value === 'string'))) ||
        typeof tenant !== 'string' ||
        tenant.length === 0 ||
        !Number.isSafeInteger(policyEpoch) ||
        (policyEpoch as number) < 0
    ) {
        throw new ProtocolError(ProtocolErrorCode.InvalidParams, 'The trusted task context is incomplete');
    }

    const scopes = [...new Set(identity.scopes)].sort();
    const canonical = JSON.stringify([
        'mcp-context-principal-v1',
        identity.clientId,
        issuer,
        subject,
        audience,
        tenant,
        scopes,
        policyEpoch
    ]);
    return createHmac('sha256', TEST_CONTEXT_HMAC_KEY).update(canonical, 'utf8').digest('hex');
}

function contextPrincipal(ctx: ServerContext): string {
    const identity = ctx.http?.authInfo;
    if (identity === undefined) {
        throw new ProtocolError(ProtocolErrorCode.InvalidParams, 'An authenticated task context is required');
    }
    return principalForAuthInfo(identity);
}

const makeRequest = (method: string, params: Record<string, unknown>): JSONRPCRequest => ({
    jsonrpc: '2.0',
    id: 1,
    method,
    params: {
        ...params,
        _meta: {
            [PROTOCOL_VERSION_META_KEY]: MODERN,
            [CLIENT_INFO_META_KEY]: { name: 'lifecycle-test-client', version: '1.0.0' },
            [CLIENT_CAPABILITIES_META_KEY]: { extensions: { [TASKS_EXTENSION_ID]: {} } }
        }
    }
});

function serverFor(tasks: TasksExtension): McpServer {
    const mcp = new McpServer(INFO, { extensions: [tasks] });
    mcp.registerTool('create_job', { inputSchema: z.object({}) }, async (_input, ctx) => tasks.create(ctx));
    return mcp;
}

async function rpc(
    tasks: TasksExtension,
    method: string,
    params: Record<string, unknown>,
    identity?: AuthInfo
): Promise<{ result?: Record<string, unknown>; error?: { code: number; message: string } }> {
    const mcp = serverFor(tasks);
    setNegotiatedProtocolVersion(mcp.server, MODERN);
    const response = await invoke(mcp.server, makeRequest(method, params), {
        classification: CLASSIFICATION,
        ...(identity === undefined ? {} : { authInfo: identity })
    });
    return (await response.json()) as { result?: Record<string, unknown>; error?: { code: number; message: string } };
}

describe('TasksExtension context lifecycle assurance', () => {
    let store: InMemoryTaskStore;

    afterEach(() => {
        store?.close();
    });

    it('demonstrates why the SDK default principal is not a full authorization-context binding', async () => {
        store = new InMemoryTaskStore();
        const tasks = new TasksExtension(store);

        const created = await rpc(tasks, 'tools/call', { name: 'create_job', arguments: {} }, authInfo(contextA));
        const taskId = created.result?.['taskId'] as string;
        expect(taskId).toBeTruthy();

        const changedContext = {
            ...contextA,
            issuer: 'https://different-issuer.example.test/',
            audience: 'different-api',
            tenant: 'tenant-b',
            scopes: ['reports:read'],
            policyEpoch: contextA.policyEpoch + 1
        };
        const read = await rpc(tasks, 'tasks/get', { taskId }, authInfo(changedContext));

        // The pinned SDK default is clientId + sub. This is documented behavior,
        // not an SDK defect: hosts needing stronger isolation must supply principal.
        expect(read.result).toMatchObject({ taskId });
    });

    it('binds get, update and cancel to the full trusted context and denies an A -> B -> A replay', async () => {
        store = new InMemoryTaskStore();
        const tasks = new TasksExtension(store, { principal: contextPrincipal });

        const created = await rpc(tasks, 'tools/call', { name: 'create_job', arguments: {} }, authInfo(contextA));
        const taskId = created.result?.['taskId'] as string;
        expect(taskId).toBeTruthy();

        const contextB = {
            ...contextA,
            tenant: 'tenant-b',
            policyEpoch: contextA.policyEpoch + 1
        };
        const contextAAfterTransition = {
            ...contextA,
            policyEpoch: contextA.policyEpoch + 2
        };

        const foreignGet = await rpc(tasks, 'tasks/get', { taskId }, authInfo(contextB));
        const foreignUpdate = await rpc(tasks, 'tasks/update', { taskId, inputResponses: {} }, authInfo(contextB));
        const foreignCancel = await rpc(tasks, 'tasks/cancel', { taskId }, authInfo(contextB));

        expect(foreignGet.error).toMatchObject({ code: ProtocolErrorCode.InvalidParams, message: 'Task not found' });
        expect(foreignUpdate.error).toEqual(foreignGet.error);
        expect(foreignCancel.error).toEqual(foreignGet.error);

        // The rejected caller-side cancel does not stop a running worker by
        // itself. A trusted host lifecycle coordinator must revoke it with
        // the original server-retained principal (or its own AbortController).
        const execution = store.handle(taskId);
        expect(execution.signal.aborted).toBe(false);
        const ownerPrincipal = principalForAuthInfo(authInfo(contextA));
        expect(await store.cancel(taskId, { principal: ownerPrincipal })).toBe(true);
        expect(execution.signal.aborted).toBe(true);

        // Mutate one binding dimension at a time. Each must produce the same
        // non-enumerating denial, including changes to only issuer, subject,
        // audience, tenant, effective scopes, policy epoch, or OAuth client.
        const isolatedContextChanges: Array<{
            context: TrustedContextFixture;
            clientId?: string;
        }> = [
            { context: { ...contextA, issuer: 'https://other-issuer.example.test/' } },
            { context: { ...contextA, subject: 'user-99' } },
            { context: { ...contextA, audience: 'other-api' } },
            { context: { ...contextA, tenant: 'tenant-b' } },
            { context: { ...contextA, scopes: ['reports:read'] } },
            { context: { ...contextA, policyEpoch: contextA.policyEpoch + 1 } },
            { context: contextA, clientId: 'another-oauth-client' }
        ];
        for (const changed of isolatedContextChanges) {
            const denied = await rpc(
                tasks,
                'tasks/get',
                { taskId },
                authInfo(changed.context, changed.clientId)
            );
            expect(denied.error).toEqual(foreignGet.error);
        }

        // Same user, tenant and scopes as A, but a new monotonic policy epoch:
        // the old task must not become reachable when the context returns to A.
        const abaRead = await rpc(tasks, 'tasks/get', { taskId }, authInfo(contextAAfterTransition));
        expect(abaRead.error).toEqual(foreignGet.error);

        const newTask = await rpc(
            tasks,
            'tools/call',
            { name: 'create_job', arguments: {} },
            authInfo(contextAAfterTransition)
        );
        const newTaskId = newTask.result?.['taskId'] as string;
        expect(newTaskId).toBeTruthy();
        expect((await rpc(tasks, 'tasks/get', { taskId: newTaskId }, authInfo(contextAAfterTransition))).result).toMatchObject({
            taskId: newTaskId
        });
    });

    it('does not let a foreign context answer an outstanding task input request', async () => {
        store = new InMemoryTaskStore();
        const tasks = new TasksExtension(store, { principal: contextPrincipal });
        const ownerPrincipal = principalForAuthInfo(authInfo(contextA));
        const { taskId } = await store.create({ ttlMs: null, principal: ownerPrincipal });
        const handle = store.handle(taskId);
        const waitingForApproval = handle.requireInput({
            approval: {
                method: 'elicitation/create',
                params: {
                    message: 'Approve the release?',
                    mode: 'form',
                    requestedSchema: { type: 'object', properties: {} }
                }
            }
        });

        expect(await store.get(taskId, { principal: ownerPrincipal })).toMatchObject({
            status: 'input_required',
            inputRequests: { approval: {} }
        });

        const foreignContext = { ...contextA, tenant: 'tenant-b', policyEpoch: contextA.policyEpoch + 1 };
        const injected = await rpc(
            tasks,
            'tasks/update',
            { taskId, inputResponses: { approval: { action: 'accept', content: {} } } },
            authInfo(foreignContext)
        );
        expect(injected.error).toMatchObject({
            code: ProtocolErrorCode.InvalidParams,
            message: 'Task not found'
        });
        expect(await store.get(taskId, { principal: ownerPrincipal })).toMatchObject({
            status: 'input_required',
            inputRequests: { approval: {} }
        });

        const accepted = await rpc(
            tasks,
            'tasks/update',
            { taskId, inputResponses: { approval: { action: 'accept', content: {} } } },
            authInfo(contextA)
        );
        expect(accepted.result).toMatchObject({ resultType: 'complete' });
        await expect(waitingForApproval).resolves.toEqual({
            approval: { action: 'accept', content: {} }
        });
        expect(await store.get(taskId, { principal: ownerPrincipal })).toMatchObject({ status: 'working' });
    });

    it('fails closed when the host cannot establish a trusted principal', async () => {
        store = new InMemoryTaskStore();
        const tasks = new TasksExtension(store, { principal: contextPrincipal });

        const anonymous = await rpc(tasks, 'tools/call', { name: 'create_job', arguments: {} });
        // Tool-handler failures are encoded as an isError CallToolResult,
        // not as a top-level JSON-RPC error. No task handle may be returned.
        expect(anonymous.error).toBeUndefined();
        expect(anonymous.result).toMatchObject({ isError: true });
        expect(anonymous.result).not.toHaveProperty('taskId');
    });
});
