/**
 * Source-pinned webhook persistence probe for the official MCP TypeScript SDK.
 *
 * This test adapter is intentionally small and test-only. It demonstrates
 * file-backed WebhookSubscriptionStore semantics across independent SQLite
 * connections, a child-process read, and a replacement EventsExtension.
 * It is not a production database adapter or a multi-host consistency claim.
 */
import { createHmac } from 'node:crypto';
import { chmodSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import { DatabaseSync } from 'node:sqlite';

import type { AuthInfo, ServerContext } from '@modelcontextprotocol/core-internal';
import { generateWebhookSecret, parseWebhookSecret, verifyWebhookSignature } from '@modelcontextprotocol/core-internal/ext/events';
import { describe, expect, it } from 'vitest';
import * as z from 'zod/v4';

import type {
    EventsOptions,
    WebhookSendOutcome,
    WebhookSendRequest,
    WebhookSubscriptionRecord,
    WebhookSubscriptionStore
} from '../../../src/ext/events/index';
import { EventsExtension } from '../../../src/ext/events/index';
import { resultOf, serve } from './harness';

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

class SQLiteWebhookSubscriptionStore implements WebhookSubscriptionStore {
    readonly #database: DatabaseSync;

    constructor(path: string) {
        this.#database = new DatabaseSync(path);
        this.#database.exec('PRAGMA journal_mode = WAL;');
        this.#database.exec('PRAGMA synchronous = FULL;');
        this.#database.exec('PRAGMA busy_timeout = 5000;');
        this.#database.exec(
            'CREATE TABLE IF NOT EXISTS webhook_subscriptions (' +
            'id TEXT PRIMARY KEY NOT NULL, ' +
            'name TEXT NOT NULL, ' +
            'record_json TEXT NOT NULL' +
            ') STRICT; ' +
            'CREATE INDEX IF NOT EXISTS webhook_subscriptions_name_idx ' +
            'ON webhook_subscriptions(name);'
        );
    }

    async get(id: string): Promise<WebhookSubscriptionRecord | undefined> {
        const row = this.#database
            .prepare('SELECT record_json FROM webhook_subscriptions WHERE id = ?')
            .get(id) as { record_json: string } | undefined;
        return row === undefined ? undefined : (JSON.parse(row.record_json) as WebhookSubscriptionRecord);
    }

    async put(record: WebhookSubscriptionRecord): Promise<void> {
        this.#database
            .prepare(
                'INSERT INTO webhook_subscriptions(id, name, record_json) VALUES (?, ?, ?) ' +
                'ON CONFLICT(id) DO UPDATE SET name = excluded.name, record_json = excluded.record_json'
            )
            .run(record.id, record.name, JSON.stringify(record));
    }

    async delete(id: string): Promise<boolean> {
        const result = this.#database.prepare('DELETE FROM webhook_subscriptions WHERE id = ?').run(id);
        return Number(result.changes) > 0;
    }

    async *listByName(name: string): AsyncIterable<WebhookSubscriptionRecord> {
        const rows = this.#database
            .prepare('SELECT record_json FROM webhook_subscriptions WHERE name = ? ORDER BY id')
            .all(name) as Array<{ record_json: string }>;
        for (const row of rows) yield JSON.parse(row.record_json) as WebhookSubscriptionRecord;
    }

    close(): void {
        if (this.#database.isOpen) this.#database.close();
    }
}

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

function principalClient(events: EventsExtension) {
    return serve(events, { authInfo: authInfo(contextA) });
}

function eventPostsFor(requests: WebhookSendRequest[], subscriptionId: string): WebhookSendRequest[] {
    return requests.filter(
        request =>
            request.headers['X-MCP-Subscription-Id'] === subscriptionId &&
            bodyOf(request)['eventId'] !== undefined
    );
}

describe('EventsExtension SQLite webhook-store restart assurance', () => {
    it('serves a persisted subscription from a replacement extension after a separate process reads the store', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-events-sqlite-'));
        const databasePath = join(directory, 'webhook-subscriptions.sqlite');
        chmodSync(directory, 0o700);
        let originalStore: SQLiteWebhookSubscriptionStore | undefined;
        let replacementStore: SQLiteWebhookSubscriptionStore | undefined;
        try {
            originalStore = new SQLiteWebhookSubscriptionStore(databasePath);
            chmodSync(databasePath, 0o600);
        const secret = generateWebhookSecret();
        const originalSender = recordingSender();
        const originalEvents = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: originalSender.sender,
            getPrincipal,
            webhookStore: originalStore
        });
        originalEvents.registerEvent('release.changed', {
            emitOnly: true,
            replay: false,
            payloadSchema: z.object({ recipientPrincipal: z.string(), version: z.string() }),
            match: (ctx, input) => input.data.recipientPrincipal === ctx.principal
        });

        const subscription = resultOf(
            await principalClient(originalEvents).rpc('events/subscribe', {
                name: 'release.changed',
                delivery: { mode: 'webhook', url: CALLBACK, secret }
            })
        ) as { id: string };

        const stored = await originalStore.get(subscription.id);
        expect(stored).toMatchObject({
            id: subscription.id,
            name: 'release.changed',
            principal: principalForClaims(authInfo(contextA)),
            url: CALLBACK
        });
        expect(stored?.secret).toBe(secret);

        // A distinct OS process opens the same file and sees the committed
        // subscription row. It prints only a row count, never the secret.
        const childRead = spawnSync(
            process.execPath,
            [
                '-e',
                [
                    "const { DatabaseSync } = require('node:sqlite');",
                    "const db = new DatabaseSync(process.argv[1], { readOnly: true });",
                    "const row = db.prepare('SELECT COUNT(*) AS count FROM webhook_subscriptions').get();",
                    "process.stdout.write(String(row.count));",
                    "db.close();"
                ].join('\n'),
                databasePath
            ],
            { encoding: 'utf8' }
        );
        expect(childRead.status, childRead.stderr).toBe(0);
        expect(childRead.stdout).toBe('1');

        originalStore.close();
        originalStore = undefined;
        replacementStore = new SQLiteWebhookSubscriptionStore(databasePath);
        const replacementSender = recordingSender();
        const replacementEvents = new EventsExtension({
            webhookTtlMs: 30 * 60_000,
            webhookSender: replacementSender.sender,
            getPrincipal,
            webhookStore: replacementStore,
            webhookRetryDelaysMs: []
        });
        const event = replacementEvents.registerEvent('release.changed', {
            emitOnly: true,
            replay: false,
            payloadSchema: z.object({ recipientPrincipal: z.string(), version: z.string() }),
            match: (ctx, input) => input.data.recipientPrincipal === ctx.principal
        });

        await event.emit({
            eventId: 'after-extension-restart',
            data: {
                recipientPrincipal: principalForClaims(authInfo(contextA)),
                version: '2.2.0'
            }
        });
        await replacementEvents.settled();

        const delivered = eventPostsFor(replacementSender.requests, subscription.id);
        expect(delivered.map(request => bodyOf(request)['eventId'])).toEqual(['after-extension-restart']);
        const delivery = delivered[0]!;
        expect(
            await verifyWebhookSignature(
                [parseWebhookSecret(secret)!],
                delivery.headers['webhook-id']!,
                Number(delivery.headers['webhook-timestamp']),
                delivery.body,
                delivery.headers['webhook-signature']!
            )
        ).toBe(true);

        } finally {
            originalStore?.close();
            replacementStore?.close();
            rmSync(directory, { recursive: true, force: true });
        }
    });
});
