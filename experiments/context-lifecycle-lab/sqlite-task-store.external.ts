/**
 * Test-only SQLite implementation of the official MCP TypeScript SDK TaskStore.
 * Not a production task engine.
 */
import { createHmac, timingSafeEqual } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';

import type { DetailedTask, Task, TaskStatus } from '@modelcontextprotocol/core/ext/tasks';
import type { CallToolResult, ClientCapabilities, InputRequests, InputResponses } from '@modelcontextprotocol/core-internal';
import {
    codecForVersion,
    missingClientCapabilities,
    MODERN_WIRE_REVISION,
    ProtocolError,
    ProtocolErrorCode,
    requiredClientCapabilitiesForInputRequest
} from '@modelcontextprotocol/core-internal';
import type { CreateTaskParams, TaskAccess, TaskStore } from '../../../src/ext/tasks/index';

type TaskRow = {
    task_id: string;
    principal_hash: string | null;
    context_json: string | null;
    client_capabilities_json: string | null;
    status: TaskStatus;
    status_message: string | null;
    created_at: number;
    last_updated_at: number;
    ttl_ms: number | null;
    poll_interval_ms: number | null;
    pending_requests_json: string | null;
    pending_responses_json: string | null;
    input_responses_json: string | null;
    used_input_keys_json: string;
    result_json: string | null;
    error_json: string | null;
    worker_owner: string | null;
    lease_until: number | null;
    fencing_token: number;
    attempt_count: number;
};

const TERMINAL: ReadonlySet<TaskStatus> = new Set(['completed', 'failed', 'cancelled']);

export interface SQLiteTaskStoreOptions {
    principalHmacKey: Buffer;
    createTaskId?: () => string;
    now?: () => number;
}

/** An opaque worker ownership claim. The fencing token is monotonic per task. */
export interface TaskExecutionLease {
    readonly taskId: string;
    readonly workerId: string;
    readonly fencingToken: number;
    readonly leaseUntil: number;
    readonly attempt: number;
}

function parseJson<T>(value: string | null, fallback: T): T {
    return value === null ? fallback : (JSON.parse(value) as T);
}

function rowTask(row: TaskRow): Task {
    return {
        taskId: row.task_id,
        status: row.status,
        ...(row.status_message === null ? {} : { statusMessage: row.status_message }),
        createdAt: new Date(row.created_at).toISOString(),
        lastUpdatedAt: new Date(row.last_updated_at).toISOString(),
        ttlMs: row.ttl_ms,
        ...(row.poll_interval_ms === null ? {} : { pollIntervalMs: row.poll_interval_ms })
    } as Task;
}

export class SQLiteTaskStore implements TaskStore {
    readonly #database: DatabaseSync;
    readonly #principalHmacKey: Buffer;
    readonly #createTaskId: () => string;
    readonly #now: () => number;

    constructor(path: string, options: SQLiteTaskStoreOptions) {
        if (!Buffer.isBuffer(options.principalHmacKey) || options.principalHmacKey.byteLength < 32) {
            throw new RangeError('principalHmacKey must contain at least 32 bytes');
        }
        this.#principalHmacKey = Buffer.from(options.principalHmacKey);
        this.#createTaskId = options.createTaskId ?? (() => crypto.randomUUID());
        this.#now = options.now ?? (() => Date.now());
        this.#database = new DatabaseSync(path);
        this.#database.exec('PRAGMA journal_mode = WAL;');
        this.#database.exec('PRAGMA synchronous = FULL;');
        this.#database.exec('PRAGMA busy_timeout = 5000;');
        this.#database.exec(
            'CREATE TABLE IF NOT EXISTS mcp_tasks (' +
                'task_id TEXT PRIMARY KEY NOT NULL, ' +
                'principal_hash TEXT, context_json TEXT, client_capabilities_json TEXT, ' +
                "status TEXT NOT NULL CHECK (status IN ('working','input_required','completed','failed','cancelled')), " +
                'status_message TEXT, created_at INTEGER NOT NULL, last_updated_at INTEGER NOT NULL, ' +
                'ttl_ms INTEGER, poll_interval_ms INTEGER, pending_requests_json TEXT, ' +
                'pending_responses_json TEXT, input_responses_json TEXT, ' +
                "used_input_keys_json TEXT NOT NULL DEFAULT '[]', result_json TEXT, error_json TEXT, " +
                'worker_owner TEXT, lease_until INTEGER, ' +
                'fencing_token INTEGER NOT NULL DEFAULT 0, attempt_count INTEGER NOT NULL DEFAULT 0' +
                ') STRICT; ' +
                'CREATE INDEX IF NOT EXISTS mcp_tasks_expiry_idx ON mcp_tasks(created_at, ttl_ms);'
        );
        this.#ensureLeaseColumns();
        this.#database.exec(
            'CREATE INDEX IF NOT EXISTS mcp_tasks_lease_idx ON mcp_tasks(status, lease_until);'
        );
    }

    close(): void {
        if (this.#database.isOpen) this.#database.close();
    }

    async create(params: CreateTaskParams): Promise<Task> {
        if (params.ttlMs !== null && (!Number.isSafeInteger(params.ttlMs) || params.ttlMs < 0)) {
            throw new RangeError('ttlMs must be a non-negative integer or null, got ' + params.ttlMs);
        }
        if (
            params.pollIntervalMs !== undefined &&
            (!Number.isSafeInteger(params.pollIntervalMs) || params.pollIntervalMs < 0)
        ) {
            throw new RangeError('pollIntervalMs must be a non-negative integer, got ' + params.pollIntervalMs);
        }
        const now = this.#now();
        const taskId = this.#createTaskId();
        const row = this.#transaction(() => {
            this.#database.prepare(
                'INSERT INTO mcp_tasks (' +
                    'task_id, principal_hash, context_json, client_capabilities_json, status, ' +
                    'created_at, last_updated_at, ttl_ms, poll_interval_ms, used_input_keys_json' +
                    ') VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)'
            ).run(
                taskId,
                this.#principalHash(params.principal),
                params.context === undefined ? null : JSON.stringify(params.context),
                params.clientCapabilities === undefined ? null : JSON.stringify(params.clientCapabilities),
                'working',
                now,
                now,
                params.ttlMs,
                params.pollIntervalMs ?? null,
                '[]'
            );
            return this.#getRow(taskId);
        });
        if (row === undefined) throw new Error('task insert committed but row could not be read');
        return rowTask(row);
    }



    /**
     * Atomically claim a runnable task. An unexpired lease is never stolen;
     * an expired lease can be reclaimed with a strictly larger fencing token.
     */
    async claimLease(
        taskId: string,
        workerId: string,
        access: TaskAccess | undefined,
        leaseMs: number
    ): Promise<TaskExecutionLease | undefined> {
        this.#validateWorker(workerId);
        this.#validateLeaseMs(leaseMs);
        return this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined || TERMINAL.has(row.status)) return undefined;
            const now = this.#now();
            if (row.lease_until !== null && row.lease_until > now) return undefined;
            const nextFence = row.fencing_token + 1;
            const attempt = row.attempt_count + 1;
            if (!Number.isSafeInteger(nextFence) || !Number.isSafeInteger(attempt)) {
                throw new RangeError('task lease generation or attempt count exceeded the safe integer range');
            }
            const leaseUntil = now + leaseMs;
            if (!Number.isSafeInteger(leaseUntil)) {
                throw new RangeError('lease deadline exceeded the safe integer range');
            }
            this.#database.prepare(
                'UPDATE mcp_tasks SET worker_owner = ?, lease_until = ?, fencing_token = ?, ' +
                    'attempt_count = ?, last_updated_at = ? WHERE task_id = ?'
            ).run(workerId, leaseUntil, nextFence, attempt, now, taskId);
            return { taskId, workerId, fencingToken: nextFence, leaseUntil, attempt };
        });
    }

    /**
     * Renew only a currently valid lease. An expired worker cannot resurrect
     * its lease, even when no replacement worker has claimed the task yet.
     */
    async renewLease(
        lease: TaskExecutionLease,
        access: TaskAccess | undefined,
        leaseMs: number
    ): Promise<TaskExecutionLease | undefined> {
        this.#validateLeaseMs(leaseMs);
        return this.#transaction(() => {
            const row = this.#leasedRow(lease, access);
            if (row === undefined || TERMINAL.has(row.status)) return undefined;
            const now = this.#now();
            const leaseUntil = now + leaseMs;
            if (!Number.isSafeInteger(leaseUntil)) {
                throw new RangeError('lease deadline exceeded the safe integer range');
            }
            this.#database.prepare(
                'UPDATE mcp_tasks SET lease_until = ?, last_updated_at = ? ' +
                    'WHERE task_id = ? AND worker_owner = ? AND fencing_token = ?'
            ).run(leaseUntil, now, lease.taskId, lease.workerId, lease.fencingToken);
            return { ...lease, leaseUntil };
        });
    }

    /** Persist progress only while this worker still owns an unexpired lease. */
    async updateStatusWithLease(
        lease: TaskExecutionLease,
        message: string,
        access?: TaskAccess
    ): Promise<boolean> {
        return this.#transaction(() => {
            const row = this.#leasedRow(lease, access);
            if (row === undefined || TERMINAL.has(row.status)) return false;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status_message = ?, last_updated_at = ? ' +
                    'WHERE task_id = ? AND worker_owner = ? AND fencing_token = ?'
            ).run(message, this.#now(), lease.taskId, lease.workerId, lease.fencingToken);
            return true;
        });
    }

    /** Request client input only while holding the current execution lease. */
    async requestInputWithLease(
        lease: TaskExecutionLease,
        requests: InputRequests,
        access?: TaskAccess
    ): Promise<boolean> {
        return this.#transaction(() => {
            const row = this.#leasedRow(lease, access);
            if (row === undefined || TERMINAL.has(row.status)) return false;
            const keys = Object.keys(requests);
            if (keys.length === 0) return true;
            if (row.pending_requests_json !== null) {
                throw new Error('Task "' + lease.taskId + '" is already waiting for input');
            }
            const used = new Set(parseJson<string[]>(row.used_input_keys_json, []));
            const reused = keys.find(key => used.has(key));
            if (reused !== undefined) {
                throw new Error('Task "' + lease.taskId + '" already used the input request key "' + reused + '"');
            }
            const capabilities = parseJson<ClientCapabilities | undefined>(
                row.client_capabilities_json,
                undefined
            );
            if (capabilities !== undefined) {
                for (const [key, request] of Object.entries(requests)) {
                    const required = requiredClientCapabilitiesForInputRequest(request);
                    if (required !== undefined && missingClientCapabilities(required, capabilities) !== undefined) {
                        throw new Error(
                            'Task "' + lease.taskId + '" cannot request input "' + key + '": client capability was not declared'
                        );
                    }
                }
            }
            for (const key of keys) used.add(key);
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, pending_requests_json = ?, pending_responses_json = ?, ' +
                    'input_responses_json = NULL, used_input_keys_json = ?, last_updated_at = ? ' +
                    'WHERE task_id = ? AND worker_owner = ? AND fencing_token = ?'
            ).run(
                'input_required',
                JSON.stringify(requests),
                '{}',
                JSON.stringify([...used]),
                this.#now(),
                lease.taskId,
                lease.workerId,
                lease.fencingToken
            );
            return true;
        });
    }

    /** Consume a completed input-response map once, but only for the current lease owner. */
    async takeInputResponsesWithLease(
        lease: TaskExecutionLease,
        access?: TaskAccess
    ): Promise<InputResponses | undefined> {
        return this.#transaction(() => {
            const row = this.#leasedRow(lease, access);
            if (row === undefined || row.input_responses_json === null) return undefined;
            const responses = parseJson<InputResponses>(row.input_responses_json, {});
            this.#database.prepare(
                'UPDATE mcp_tasks SET input_responses_json = NULL, last_updated_at = ? ' +
                    'WHERE task_id = ? AND worker_owner = ? AND fencing_token = ?'
            ).run(this.#now(), lease.taskId, lease.workerId, lease.fencingToken);
            return responses;
        });
    }

    /** Complete a task only when the caller presents the current unexpired fencing token. */
    async completeWithLease(
        lease: TaskExecutionLease,
        result: CallToolResult,
        access?: TaskAccess
    ): Promise<boolean> {
        return this.#transaction(() => {
            const row = this.#leasedRow(lease, access);
            if (row === undefined || TERMINAL.has(row.status)) return false;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, result_json = ?, error_json = NULL, ' +
                    'pending_requests_json = NULL, pending_responses_json = NULL, input_responses_json = NULL, ' +
                    'worker_owner = NULL, lease_until = NULL, fencing_token = fencing_token + 1, ' +
                    'last_updated_at = ? WHERE task_id = ? AND worker_owner = ? AND fencing_token = ?'
            ).run(
                'completed',
                JSON.stringify(result),
                this.#now(),
                lease.taskId,
                lease.workerId,
                lease.fencingToken
            );
            return true;
        });
    }

    /** Fail a task only when the caller presents the current unexpired fencing token. */
    async failWithLease(
        lease: TaskExecutionLease,
        error: { code: number; message: string; data?: unknown },
        access?: TaskAccess
    ): Promise<boolean> {
        return this.#transaction(() => {
            const row = this.#leasedRow(lease, access);
            if (row === undefined || TERMINAL.has(row.status)) return false;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, status_message = ?, error_json = ?, result_json = NULL, ' +
                    'pending_requests_json = NULL, pending_responses_json = NULL, input_responses_json = NULL, ' +
                    'worker_owner = NULL, lease_until = NULL, fencing_token = fencing_token + 1, ' +
                    'last_updated_at = ? WHERE task_id = ? AND worker_owner = ? AND fencing_token = ?'
            ).run(
                'failed',
                error.message,
                JSON.stringify(error),
                this.#now(),
                lease.taskId,
                lease.workerId,
                lease.fencingToken
            );
            return true;
        });
    }


    async get(taskId: string, access?: TaskAccess): Promise<DetailedTask | undefined> {
        return this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            return row === undefined ? undefined : this.#detailed(row);
        });
    }

    async update(taskId: string, inputResponses: InputResponses, access?: TaskAccess): Promise<boolean> {
        return this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined) return false;
            if (TERMINAL.has(row.status)) return true;
            const requests = parseJson<InputRequests | undefined>(row.pending_requests_json, undefined);
            if (requests === undefined || row.status !== 'input_required') return true;
            const responses = parseJson<InputResponses>(row.pending_responses_json, {});
            const accepted: InputResponses = {};
            for (const [key, response] of Object.entries(inputResponses)) {
                if (!Object.hasOwn(requests, key) || Object.hasOwn(responses, key)) continue;
                const method = requests[key]!.method;
                const outcome = codecForVersion(MODERN_WIRE_REVISION).validateInputResponse(method, response);
                if (!outcome.ok && outcome.reason === 'invalid') {
                    throw new ProtocolError(
                        ProtocolErrorCode.InvalidParams,
                        'inputResponses["' + key + '"] is not a valid ' + method + ' result'
                    );
                }
                accepted[key] = response;
            }
            Object.assign(responses, accepted);
            const now = this.#now();
            const allAnswered = Object.keys(requests).every(key => Object.hasOwn(responses, key));
            if (allAnswered) {
                this.#database.prepare(
                    'UPDATE mcp_tasks SET status = ?, last_updated_at = ?, ' +
                        'pending_requests_json = NULL, pending_responses_json = NULL, input_responses_json = ? ' +
                        'WHERE task_id = ?'
                ).run('working', now, JSON.stringify(responses), taskId);
            } else {
                this.#database.prepare(
                    'UPDATE mcp_tasks SET pending_responses_json = ?, last_updated_at = ? WHERE task_id = ?'
                ).run(JSON.stringify(responses), now, taskId);
            }
            return true;
        });
    }

    async cancel(taskId: string, access?: TaskAccess): Promise<boolean> {
        return this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined) return false;
            if (TERMINAL.has(row.status)) return true;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, last_updated_at = ?, ' +
                    'pending_requests_json = NULL, pending_responses_json = NULL, input_responses_json = NULL, ' +
                    'worker_owner = NULL, lease_until = NULL, fencing_token = fencing_token + 1 ' +
                    'WHERE task_id = ?'
            ).run('cancelled', this.#now(), taskId);
            return true;
        });
    }

    /** Persist an execution-side elicitation request; not part of the SDK TaskStore interface. */
    async requestInput(taskId: string, requests: InputRequests, access?: TaskAccess): Promise<void> {
        await this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined) throw new Error('Task "' + taskId + '" not found');
            if (TERMINAL.has(row.status)) throw new Error('Task "' + taskId + '" is no longer running');
            const keys = Object.keys(requests);
            if (keys.length === 0) return;
            if (row.pending_requests_json !== null) {
                throw new Error('Task "' + taskId + '" is already waiting for input');
            }
            const used = new Set(parseJson<string[]>(row.used_input_keys_json, []));
            const reused = keys.find(key => used.has(key));
            if (reused !== undefined) {
                throw new Error('Task "' + taskId + '" already used the input request key "' + reused + '"');
            }
            const capabilities = parseJson<ClientCapabilities | undefined>(
                row.client_capabilities_json,
                undefined
            );
            if (capabilities !== undefined) {
                for (const [key, request] of Object.entries(requests)) {
                    const required = requiredClientCapabilitiesForInputRequest(request);
                    if (required !== undefined && missingClientCapabilities(required, capabilities) !== undefined) {
                        throw new Error(
                            'Task "' + taskId + '" cannot request input "' + key + '": client capability was not declared'
                        );
                    }
                }
            }
            for (const key of keys) used.add(key);
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, pending_requests_json = ?, ' +
                    'pending_responses_json = ?, input_responses_json = NULL, used_input_keys_json = ?, ' +
                    'last_updated_at = ? WHERE task_id = ?'
            ).run('input_required', JSON.stringify(requests), '{}', JSON.stringify([...used]), this.#now(), taskId);
        });
    }

    /** Atomically take a complete response map after tasks/update has answered every key. */
    async takeInputResponses(taskId: string, access?: TaskAccess): Promise<InputResponses | undefined> {
        return this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined || row.input_responses_json === null) return undefined;
            const responses = parseJson<InputResponses>(row.input_responses_json, {});
            this.#database.prepare('UPDATE mcp_tasks SET input_responses_json = NULL WHERE task_id = ?').run(taskId);
            return responses;
        });
    }

    async status(taskId: string, message: string, access?: TaskAccess): Promise<void> {
        await this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined || TERMINAL.has(row.status)) return;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status_message = ?, last_updated_at = ? WHERE task_id = ?'
            ).run(message, this.#now(), taskId);
        });
    }

    async complete(taskId: string, result: CallToolResult, access?: TaskAccess): Promise<void> {
        await this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined || TERMINAL.has(row.status)) return;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, result_json = ?, error_json = NULL, ' +
                    'pending_requests_json = NULL, pending_responses_json = NULL, input_responses_json = NULL, ' +
                    'worker_owner = NULL, lease_until = NULL, fencing_token = fencing_token + 1, ' +
                    'last_updated_at = ? WHERE task_id = ?'
            ).run('completed', JSON.stringify(result), this.#now(), taskId);
        });
    }

    async fail(
        taskId: string,
        error: { code: number; message: string; data?: unknown },
        access?: TaskAccess
    ): Promise<void> {
        await this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            if (row === undefined || TERMINAL.has(row.status)) return;
            this.#database.prepare(
                'UPDATE mcp_tasks SET status = ?, status_message = ?, error_json = ?, result_json = NULL, ' +
                    'pending_requests_json = NULL, pending_responses_json = NULL, input_responses_json = NULL, ' +
                    'worker_owner = NULL, lease_until = NULL, fencing_token = fencing_token + 1, ' +
                    'last_updated_at = ? WHERE task_id = ?'
            ).run('failed', error.message, JSON.stringify(error), this.#now(), taskId);
        });
    }

    async executionContext(taskId: string, access?: TaskAccess): Promise<Record<string, unknown> | undefined> {
        return this.#transaction(() => {
            const row = this.#lookup(taskId, access);
            return row === undefined
                ? undefined
                : parseJson<Record<string, unknown> | undefined>(row.context_json, undefined);
        });
    }

    #ensureLeaseColumns(): void {
        const rows = this.#database.prepare('PRAGMA table_info(mcp_tasks)').all() as Array<{ name: string }>;
        const columns = new Set(rows.map(row => row.name));
        const migrations: ReadonlyArray<readonly [string, string]> = [
            ['worker_owner', 'ALTER TABLE mcp_tasks ADD COLUMN worker_owner TEXT'],
            ['lease_until', 'ALTER TABLE mcp_tasks ADD COLUMN lease_until INTEGER'],
            ['fencing_token', 'ALTER TABLE mcp_tasks ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0'],
            ['attempt_count', 'ALTER TABLE mcp_tasks ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0']
        ];
        for (const [column, statement] of migrations) {
            if (!columns.has(column)) this.#database.exec(statement);
        }
    }

    #validateWorker(workerId: string): void {
        if (typeof workerId !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(workerId)) {
            throw new TypeError('workerId must be a bounded opaque identifier');
        }
    }

    #validateLeaseMs(leaseMs: number): void {
        if (!Number.isSafeInteger(leaseMs) || leaseMs < 25 || leaseMs > 24 * 60 * 60 * 1000) {
            throw new RangeError('leaseMs must be a safe integer from 25 ms through 24 hours');
        }
    }

    #leasedRow(
        lease: TaskExecutionLease,
        access?: TaskAccess
    ): TaskRow | undefined {
        if (
            lease === null ||
            typeof lease !== 'object' ||
            typeof lease.taskId !== 'string' ||
            typeof lease.workerId !== 'string' ||
            !Number.isSafeInteger(lease.fencingToken) ||
            lease.fencingToken < 1
        ) {
            return undefined;
        }
        const row = this.#lookup(lease.taskId, access);
        if (
            row === undefined ||
            row.worker_owner !== lease.workerId ||
            row.fencing_token !== lease.fencingToken ||
            row.lease_until === null ||
            row.lease_until <= this.#now()
        ) {
            return undefined;
        }
        return row;
    }

    #principalHash(principal: string | undefined): string | null {
        if (principal === undefined) return null;
        if (typeof principal !== 'string' || principal.length === 0) {
            throw new TypeError('principal must be a non-empty string when supplied');
        }
        return createHmac('sha256', this.#principalHmacKey)
            .update('mcp-task-principal-v1\0', 'utf8')
            .update(principal, 'utf8')
            .digest('hex');
    }

    #principalMatches(storedHash: string | null, principal: string | undefined): boolean {
        if (storedHash === null) return true;
        if (principal === undefined) return false;
        const expected = this.#principalHash(principal);
        if (expected === null || expected.length !== storedHash.length) return false;
        return timingSafeEqual(Buffer.from(storedHash, 'hex'), Buffer.from(expected, 'hex'));
    }

    #getRow(taskId: string): TaskRow | undefined {
        return this.#database.prepare('SELECT * FROM mcp_tasks WHERE task_id = ?').get(taskId) as
            | TaskRow
            | undefined;
    }

    #lookup(taskId: string, access?: TaskAccess): TaskRow | undefined {
        const row = this.#getRow(taskId);
        if (row === undefined) return undefined;
        if (row.ttl_ms !== null && row.created_at + row.ttl_ms <= this.#now()) {
            this.#database.prepare('DELETE FROM mcp_tasks WHERE task_id = ?').run(taskId);
            return undefined;
        }
        if (!this.#principalMatches(row.principal_hash, access?.principal)) return undefined;
        return row;
    }

    #detailed(row: TaskRow): DetailedTask {
        const base = rowTask(row);
        switch (row.status) {
            case 'working':
                return { ...base, status: 'working' };
            case 'input_required': {
                const requests = parseJson<InputRequests>(row.pending_requests_json, {});
                const responses = parseJson<InputResponses>(row.pending_responses_json, {});
                const inputRequests: InputRequests = {};
                for (const [key, request] of Object.entries(requests)) {
                    if (!Object.hasOwn(responses, key)) inputRequests[key] = request;
                }
                return { ...base, status: 'input_required', inputRequests };
            }
            case 'completed':
                return {
                    ...base,
                    status: 'completed',
                    result: parseJson<{ [key: string]: unknown }>(row.result_json, { content: [] })
                };
            case 'failed':
                return {
                    ...base,
                    status: 'failed',
                    error: parseJson<{ code: number; message: string; data?: unknown }>(
                        row.error_json,
                        { code: -32_603, message: 'Task failed' }
                    )
                };
            case 'cancelled':
                return { ...base, status: 'cancelled' };
        }
    }

    #transaction<T>(operation: () => T): T {
        this.#database.exec('BEGIN IMMEDIATE;');
        try {
            const result = operation();
            this.#database.exec('COMMIT;');
            return result;
        } catch (error) {
            this.#database.exec('ROLLBACK;');
            throw error;
        }
    }
}
