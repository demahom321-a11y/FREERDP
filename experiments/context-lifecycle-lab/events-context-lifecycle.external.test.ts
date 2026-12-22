/**
 * Source-pinned Events lifecycle assurance for the official TypeScript MCP SDK.
 *
 * The tests use the real EventsExtension and its real webhook lifecycle with
 * an in-memory store and a recording sender. AuthInfo is supplied as a
 * synthetic trusted-host fixture; no real identity provider is contacted.
 */
import { createHmac } from 'node:crypto';

import type { AuthInfo, ServerContext } from '@modelcontextprotocol/core-internal';
import { generateWebhookSecret, parseWebhookSecret, verifyWebhookSignature } from '@modelcontextprotocol/core-internal/ext/events';
import { describe, expect, it } from 'vitest';
import * as z from 'zod/v4';

import type { EventsOptions, WebhookSendRequest, WebhookSendOutcome } from '../../../src/ext/events/index';
import { EventsExtension } from '../../../src/ext/events/index';
import { errorOf, resultOf, serve } from './harness';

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
    scopes: ['events:subscribe', 'releases:read'],
    policyEpoch: 17
};

const CALLBACK = 'https://hooks.example.test/mcp';
const TEST_CONTEXT_HMAC_KEY = Buffer.from('mcp-context-lifecycle-test-key-2026-12-22');
function authInfo(context: TrustedContextFixture): AuthInfo {
    return {
        token: 'synthetic-fixture-only-not-a-credential',
        clientId: 'shared-mcp-client',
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

function principalForClaims(identity: AuthInfo): string {
    const extra = identity.extra ?? {};
    const issuer = extra['iss'];
    const subject = extra['sub'];
    const audience = extra['aud'];
    const tenant = extra['tenant'];
    const policyEpoch = extra['policy_epoch'];
    if (
        typeof issuer !== 'string' ||
        (typeof subject !== 'string' && typeof subject !== 'number') ||
        typeof audience !== 'string' ||
        typeof tenant !== 'string' ||
        !Number.isSafeInteger(policyEpoch)
    ) {
        throw new Error('incomplete trusted identity fixture');
    }
    const canonical = JSON.stringify([
        'mcp-context-principal-v1',
        identity.clientId,
        issuer,
        subject,
        audience,
        tenant,
        [...new Set(identity.scopes)].sort(),
        policyEpoch
    ]);
    return createHmac('sha256', TEST_CONTEXT_HMAC_KEY).update(canonical, 'utf8').digest('hex');
}

const getPrincipal: NonNullable<EventsOptions['getPrincipal']> = (ctx: ServerContext) => {
    const identity = ctx.http?.authInfo;
    return identity === undefined ? null : principalForClaims(identity);
};

function bodyOf(request: WebhookSendRequest): Record<string, unknown> {
    return JSON.parse(request.body) as Record<string, unknown>;
}

function recordingSender() {
    const requests: WebhookSendRequest[] = [];
    const sender = async (request: WebhookSendRequest): Promise<WebhookSendOutcome> => {
        requests.push(request);
        const body = bodyOf(request);
        if (body['type'] === 'verification') {
            return { status: 200, body: JSON.stringify({ challenge: body['challenge'] }) };
        }
        return { status: 200, body: '' };
    };
    return { sender, requests };
}

function principalClient(events: EventsExtension, context: TrustedContextFixture) {
    return serve(events, { authInfo: authInfo(context) });
}

function eventPostsFor(requests: WebhookSendRequest[], subscriptionId: string): WebhookSendRequest[] {
    return requests.filter(request => request.headers['X-MCP-Subscription-Id'] === subscriptionId && bodyOf(request)['eventId'] !== undefined);
}

describe('EventsExtension context lifecycle assurance', () => {
    it('isolates poll leases and event reads across distinct authorization principals', async () => {
        const { sender } = recordingSender();
        const events = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: sender,
            getPrincipal
        });
        const event = events.registerEvent('release.changed', {
            emitOnly: true,
            replay: true,
            payloadSchema: z.object({ recipientPrincipal: z.string(), version: z.string() }),
            match: (ctx, input) => input.data.recipientPrincipal === ctx.principal
        });

        const contextB = { ...contextA, tenant: 'tenant-b', policyEpoch: contextA.policyEpoch + 1 };
        const clientA = principalClient(events, contextA);
        const clientB = principalClient(events, contextB);

        const initialA = resultOf(await clientA.rpc('events/poll', { name: 'release.changed', cursor: null })) as {
            cursor: string | null;
        };
        const initialB = resultOf(await clientB.rpc('events/poll', { name: 'release.changed', cursor: null })) as {
            cursor: string | null;
        };

        expect(initialA.cursor).toBe(initialB.cursor);

        await event.emit({
            eventId: 'poll-event-for-a-only',
            data: {
                recipientPrincipal: principalForClaims(authInfo(contextA)),
                version: '2.1.0'
            }
        });

        const readA = resultOf(
            await clientA.rpc('events/poll', { name: 'release.changed', cursor: initialA.cursor })
        ) as { events: Array<{ eventId: string }> };
        const readB = resultOf(
            await clientB.rpc('events/poll', { name: 'release.changed', cursor: initialB.cursor })
        ) as { events: Array<{ eventId: string }> };

        expect(readA.events.map(item => item.eventId)).toEqual(['poll-event-for-a-only']);
        expect(readB.events).toHaveLength(0);
    });


    it('partitions webhook subscriptions by the full principal and keeps A events out of B subscriptions', async () => {
        const { sender, requests } = recordingSender();
        const events = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: sender,
            getPrincipal,
            webhookRetryDelaysMs: []
        });
        const event = events.registerEvent('release.changed', {
            emitOnly: true,
            replay: false,
            payloadSchema: z.object({ recipientPrincipal: z.string(), version: z.string() }),
            match: (ctx, input) => input.data.recipientPrincipal === ctx.principal
        });

        const clientA = principalClient(events, contextA);
        const contextB = { ...contextA, tenant: 'tenant-b', policyEpoch: contextA.policyEpoch + 1 };
        const clientB = principalClient(events, contextB);
        const secretA = generateWebhookSecret();
        const secretB = generateWebhookSecret();

        const subscribedA = resultOf(
            await clientA.rpc('events/subscribe', {
                name: 'release.changed',
                delivery: { mode: 'webhook', url: CALLBACK, secret: secretA }
            })
        ) as { id: string };
        const subscribedB = resultOf(
            await clientB.rpc('events/subscribe', {
                name: 'release.changed',
                delivery: { mode: 'webhook', url: CALLBACK, secret: secretB }
            })
        ) as { id: string };

        expect(subscribedA.id).not.toBe(subscribedB.id);

        await event.emit({
            eventId: 'release-for-tenant-a',
            data: {
                recipientPrincipal: principalForClaims(authInfo(contextA)),
                version: '2.0.0'
            }
        });
        await events.settled();

        const deliveredA = eventPostsFor(requests, subscribedA.id);
        const deliveredB = eventPostsFor(requests, subscribedB.id);
        expect(deliveredA.map(request => bodyOf(request)['eventId'])).toEqual(['release-for-tenant-a']);
        expect(deliveredB).toHaveLength(0);

        const delivery = deliveredA[0]!;
        expect(
            await verifyWebhookSignature(
                [parseWebhookSecret(secretA)!],
                delivery.headers['webhook-id']!,
                Number(delivery.headers['webhook-timestamp']),
                delivery.body,
                delivery.headers['webhook-signature']!
            )
        ).toBe(true);
    });

    it('does not let a later policy epoch unsubscribe an earlier epoch subscription', async () => {
        const { sender, requests } = recordingSender();
        const events = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: sender,
            getPrincipal,
            webhookRetryDelaysMs: []
        });
        const event = events.registerEvent('release.changed', {
            emitOnly: true,
            replay: false,
            payloadSchema: z.object({ recipientPrincipal: z.string(), version: z.string() }),
            match: (ctx, input) => input.data.recipientPrincipal === ctx.principal
        });

        const oldContext = contextA;
        const newContext = { ...contextA, policyEpoch: contextA.policyEpoch + 1 };
        const oldClient = principalClient(events, oldContext);
        const newClient = principalClient(events, newContext);
        const secret = generateWebhookSecret();

        const oldSubscription = resultOf(
            await oldClient.rpc('events/subscribe', {
                name: 'release.changed',
                delivery: { mode: 'webhook', url: CALLBACK, secret }
            })
        ) as { id: string };

        const attemptedUnsubscribe = await newClient.rpc('events/unsubscribe', {
            name: 'release.changed',
            delivery: { mode: 'webhook', url: CALLBACK }
        });
        expect(errorOf(attemptedUnsubscribe)).toMatchObject({ data: { kind: 'subscription' } });

        await event.emit({
            eventId: 'still-owned-by-old-epoch',
            data: {
                recipientPrincipal: principalForClaims(authInfo(oldContext)),
                version: '2.0.1'
            }
        });
        await events.settled();

        expect(eventPostsFor(requests, oldSubscription.id).map(request => bodyOf(request)['eventId'])).toEqual([
            'still-owned-by-old-epoch'
        ]);
    });

    it('rechecks live policy before delivering to a subscription from an old epoch', async () => {
        const { sender, requests } = recordingSender();
        const activePrincipals = new Set([principalForClaims(authInfo(contextA))]);
        const events = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: sender,
            getPrincipal,
            webhookRetryDelaysMs: []
        });
        const event = events.registerEvent('release.changed', {
            emitOnly: true,
            replay: false,
            payloadSchema: z.object({ recipientPrincipal: z.string(), version: z.string() }),
            match: (ctx, input) =>
                typeof ctx.principal === 'string' &&
                activePrincipals.has(ctx.principal) &&
                input.data.recipientPrincipal === ctx.principal
        });

        const oldContext = contextA;
        const oldPrincipal = principalForClaims(authInfo(oldContext));
        const oldClient = principalClient(events, oldContext);
        const oldSubscription = resultOf(
            await oldClient.rpc('events/subscribe', {
                name: 'release.changed',
                delivery: { mode: 'webhook', url: CALLBACK, secret: generateWebhookSecret() }
            })
        ) as { id: string };

        const newContext = { ...contextA, policyEpoch: contextA.policyEpoch + 1 };
        const newPrincipal = principalForClaims(authInfo(newContext));
        activePrincipals.clear();
        activePrincipals.add(newPrincipal);

        const newClient = principalClient(events, newContext);
        const newSubscription = resultOf(
            await newClient.rpc('events/subscribe', {
                name: 'release.changed',
                delivery: { mode: 'webhook', url: CALLBACK, secret: generateWebhookSecret() }
            })
        ) as { id: string };
        expect(newSubscription.id).not.toBe(oldSubscription.id);

        await event.emit({
            eventId: 'stale-old-epoch-event',
            data: { recipientPrincipal: oldPrincipal, version: '2.0.2' }
        });
        await event.emit({
            eventId: 'current-new-epoch-event',
            data: { recipientPrincipal: newPrincipal, version: '2.0.3' }
        });
        await events.settled();

        expect(eventPostsFor(requests, oldSubscription.id)).toHaveLength(0);
        expect(eventPostsFor(requests, newSubscription.id).map(request => bodyOf(request)['eventId'])).toEqual([
            'current-new-epoch-event'
        ]);
    });

    it('refuses webhook subscription creation without a trusted principal', async () => {
        const { sender, requests } = recordingSender();
        const events = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: sender,
            getPrincipal
        });
        events.registerEvent('release.changed', {
            emitOnly: true,
            replay: false,
            payloadSchema: z.object({ version: z.string() })
        });

        const anonymous = serve(events, { responseMode: 'json' });
        const response = await anonymous.rpc('events/subscribe', {
            name: 'release.changed',
            delivery: { mode: 'webhook', url: CALLBACK, secret: generateWebhookSecret() }
        });

        expect(errorOf(response)).toMatchObject({ code: -32_024 });
        expect(requests).toHaveLength(0);
    });
});
