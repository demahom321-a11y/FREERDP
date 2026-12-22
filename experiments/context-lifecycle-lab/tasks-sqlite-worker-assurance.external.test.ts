import { createHash } from 'node:crypto';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DatabaseSync } from 'node:sqlite';

import type { InputRequests } from '@modelcontextprotocol/core-internal';
import { afterEach, afterAll, describe, expect, it } from 'vitest';

import { SQLiteTaskStore, type TaskExecutionLease } from './sqlite-task-store.external';

const KEY = Buffer.from('sqlite-task-store-context-key-2026-12-22');
const OWNER = 'owner-context-fingerprint-v1';
const FOREIGN = 'foreign-context-fingerprint-v1';
const TEST_FILE = fileURLToPath(import.meta.url);
const TEST_DIRECTORY = dirname(TEST_FILE);
const ADAPTER_FILE = join(TEST_DIRECTORY, 'sqlite-task-store.external.ts');
const WORKER = join(TEST_DIRECTORY, 'sqlite-task-store.worker.external.ts');
let passedCases = 0;

function sha256File(path: string): string {
    return createHash('sha256').update(readFileSync(path)).digest('hex');
}

const approvalRequest: InputRequests = {
    approval: {
        method: 'elicitation/create',
        params: {
            message: 'Choose a worker-owned response',
            mode: 'form',
            requestedSchema: {
                type: 'object',
                properties: { choice: { type: 'string' } },
                required: ['choice']
            }
        }
    }
};

function worker(
    mode: string,
    databasePath: string,
    taskId: string,
    principal: string,
    extraArgs: string[] = [],
    extraEnv: Record<string, string> = {}
): ChildProcessWithoutNullStreams {
    return spawn(
        process.execPath,
        ['--import', 'tsx', WORKER, mode, databasePath, taskId, principal, ...extraArgs],
        {
            cwd: process.cwd(),
            env: {
                ...process.env,
                MCPRC_TASK_HMAC_KEY: KEY.toString('base64'),
                ...extraEnv
            },
            stdio: ['ignore', 'pipe', 'pipe']
        }
    );
}

function waitForMarker(child: ChildProcessWithoutNullStreams, marker: string): Promise<void> {
    return new Promise((resolve, reject) => {
        let output = '';
        const timeout = setTimeout(() => reject(new Error('worker did not emit readiness marker')), 10_000);
        child.stdout.on('data', chunk => {
            output += chunk.toString();
            if (output.includes(marker)) {
                clearTimeout(timeout);
                resolve();
            }
        });
        child.stderr.on('data', chunk => {
            output += chunk.toString();
        });
        child.once('error', error => {
            clearTimeout(timeout);
            reject(error);
        });
        child.once('exit', code => {
            if (code !== 0) {
                clearTimeout(timeout);
                reject(new Error('worker exited before readiness marker: ' + code + ' ' + output));
            }
        });
    });
}

function waitForExit(
    child: ChildProcessWithoutNullStreams
): Promise<{ code: number | null; signal: NodeJS.Signals | null; stdout: string; stderr: string }> {
    return new Promise((resolve, reject) => {
        let stdout = '';
        let stderr = '';
        child.stdout.on('data', chunk => { stdout += chunk.toString(); });
        child.stderr.on('data', chunk => { stderr += chunk.toString(); });
        child.once('error', reject);
        child.once('close', (code, signal) => resolve({ code, signal, stdout, stderr }));
    });
}


function waitForJsonLine(child: ChildProcessWithoutNullStreams): Promise<Record<string, unknown>> {
    return new Promise((resolve, reject) => {
        let buffered = '';
        const timeout = setTimeout(() => reject(new Error('worker did not emit JSON lease evidence')), 10_000);
        child.stdout.on('data', chunk => {
            buffered += chunk.toString();
            const newline = buffered.indexOf('\n');
            if (newline < 0) return;
            const line = buffered.slice(0, newline).trim();
            clearTimeout(timeout);
            try {
                resolve(JSON.parse(line) as Record<string, unknown>);
            } catch (error) {
                reject(error);
            }
        });
        child.stderr.on('data', chunk => {
            buffered += chunk.toString();
        });
        child.once('error', error => {
            clearTimeout(timeout);
            reject(error);
        });
        child.once('exit', code => {
            if (code !== 0) {
                clearTimeout(timeout);
                reject(new Error('worker exited before JSON evidence: ' + code));
            }
        });
    });
}

function delay(milliseconds: number): Promise<void> {
    return new Promise(resolve => setTimeout(resolve, milliseconds));
}

function lastJsonLine(output: string): Record<string, unknown> {
    const line = output.trim().split('\n').filter(Boolean).at(-1);
    if (line === undefined) throw new Error('worker emitted no JSON evidence');
    return JSON.parse(line) as Record<string, unknown>;
}

function openStore(path: string): SQLiteTaskStore {
    return new SQLiteTaskStore(path, { principalHmacKey: KEY });
}

describe('SQLite TaskStore independent-worker assurance', () => {
    const directories: string[] = [];

    afterEach(() => {
        for (const directory of directories.splice(0)) {
            rmSync(directory, { recursive: true, force: true });
        }
    });

    it('survives process restart and denies a foreign worker while the owner resumes and completes', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-tasks-sqlite-'));
        directories.push(directory);
        chmodSync(directory, 0o700);
        const databasePath = join(directory, 'tasks.sqlite');

        const firstProcessStore = openStore(databasePath);
        const task = await firstProcessStore.create({
            ttlMs: null,
            principal: OWNER,
            context: { tool: 'approval-flow', workItem: 'release-42' }
        });
        firstProcessStore.close();
        chmodSync(databasePath, 0o600);

        // The persisted authorization binding is a keyed digest, not the raw principal.
        const inspect = new DatabaseSync(databasePath, { readOnly: true });
        const stored = inspect.prepare('SELECT principal_hash FROM mcp_tasks WHERE task_id = ?')
            .get(task.taskId) as { principal_hash: string };
        expect(stored.principal_hash).toMatch(/^[a-f0-9]{64}$/);
        expect(stored.principal_hash).not.toContain(OWNER);
        inspect.close();

        // Worker A is an independent OS process. It reopens the store, resumes
        // the committed task and waits for an owner response written by another process.
        const ownerWorker = worker('owner', databasePath, task.taskId, OWNER);
        const ownerExit = waitForExit(ownerWorker);
        await waitForMarker(ownerWorker, 'READY\n');

        // Worker B opens the same file with a different context. It must not
        // read, answer, or cancel the task while worker A is active.
        const foreignWorker = worker('foreign', databasePath, task.taskId, FOREIGN);
        const foreignExit = await waitForExit(foreignWorker);
        expect(foreignExit.code, foreignExit.stderr).toBe(0);
        expect(lastJsonLine(foreignExit.stdout)).toEqual({
            status: 'DENIED',
            get_hidden: true,
            update_denied: true,
            cancel_denied: true
        });

        const coordinatorStore = openStore(databasePath);
        expect(await coordinatorStore.get(task.taskId, { principal: OWNER })).toMatchObject({
            taskId: task.taskId,
            status: 'input_required',
            inputRequests: { approval: {} }
        });
        expect(await coordinatorStore.get(task.taskId, { principal: FOREIGN })).toBeUndefined();
        expect(await coordinatorStore.update(
            task.taskId,
            { approval: { action: 'accept', content: { choice: 'approved-by-owner' } } },
            { principal: OWNER }
        )).toBe(true);
        coordinatorStore.close();

        const ownerResult = await ownerExit;
        expect(ownerResult.code, ownerResult.stderr).toBe(0);
        expect(lastJsonLine(ownerResult.stdout)).toEqual({
            status: 'COMPLETED',
            choice: 'approved-by-owner'
        });

        // A fresh third connection reads the terminal task after worker A exits.
        const restartedStore = openStore(databasePath);
        expect(await restartedStore.get(task.taskId, { principal: OWNER })).toMatchObject({
            status: 'completed',
            result: {
                content: [{ type: 'text', text: 'completed:approved-by-owner' }]
            }
        });
        expect(await restartedStore.get(task.taskId, { principal: FOREIGN })).toBeUndefined();
        restartedStore.close();
        passedCases += 1;
    });

    it('serializes competing same-principal input updates across two worker processes', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-tasks-race-'));
        directories.push(directory);
        chmodSync(directory, 0o700);
        const databasePath = join(directory, 'tasks.sqlite');
        const barrierPath = join(directory, 'start-race');
        const store = openStore(databasePath);
        const task = await store.create({ ttlMs: null, principal: OWNER });
        const inputLease = await store.claimLease(task.taskId, 'race-input-owner', { principal: OWNER }, 10_000);
        expect(inputLease).toBeDefined();
        expect(await store.requestInputWithLease(inputLease!, approvalRequest, { principal: OWNER })).toBe(true);
        expect(await store.releaseLease(inputLease!, { principal: OWNER })).toBe(true);
        store.close();
        chmodSync(databasePath, 0o600);

        const left = worker('race-update', databasePath, task.taskId, OWNER, [barrierPath], {
            MCPRC_RACE_VALUE: 'left-worker'
        });
        const right = worker('race-update', databasePath, task.taskId, OWNER, [barrierPath], {
            MCPRC_RACE_VALUE: 'right-worker'
        });
        const leftExit = waitForExit(left);
        const rightExit = waitForExit(right);
        await Promise.all([waitForMarker(left, 'READY\n'), waitForMarker(right, 'READY\n')]);
        writeFileSync(barrierPath, 'go\n', { mode: 0o600 });

        const [leftResult, rightResult] = await Promise.all([leftExit, rightExit]);
        expect(leftResult.code, leftResult.stderr).toBe(0);
        expect(rightResult.code, rightResult.stderr).toBe(0);
        expect(lastJsonLine(leftResult.stdout)).toMatchObject({ status: 'UPDATED', accepted: true });
        expect(lastJsonLine(rightResult.stdout)).toMatchObject({ status: 'UPDATED', accepted: true });

        const reopened = openStore(databasePath);
        expect(await reopened.get(task.taskId, { principal: OWNER })).toMatchObject({ status: 'working' });
        const settleLease = await reopened.claimLease(task.taskId, 'race-settler', { principal: OWNER }, 1_000);
        expect(settleLease).toBeDefined();
        const responses = await reopened.takeInputResponsesWithLease(settleLease!, { principal: OWNER });
        const winner = responses?.approval;
        expect(winner?.action).toBe('accept');
        expect(['left-worker', 'right-worker']).toContain(winner?.content?.['choice']);
        expect(await reopened.takeInputResponsesWithLease(settleLease!, { principal: OWNER })).toBeUndefined();
        expect(await reopened.completeWithLease(settleLease!, {
            content: [{ type: 'text', text: 'race settled' }]
        }, { principal: OWNER })).toBe(true);
        expect(await reopened.get(task.taskId, { principal: OWNER })).toMatchObject({ status: 'completed' });
        reopened.close();
        passedCases += 1;
    });

    it('expires tasks at their persisted deadline and validates invalid retention settings', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-tasks-ttl-'));
        directories.push(directory);
        const databasePath = join(directory, 'tasks.sqlite');
        let now = 1_800_000_000_000;
        const store = new SQLiteTaskStore(databasePath, {
            principalHmacKey: KEY,
            now: () => now
        });
        await expect(store.create({ ttlMs: -1 })).rejects.toBeInstanceOf(RangeError);
        await expect(store.create({ ttlMs: null, pollIntervalMs: 1.5 })).rejects.toBeInstanceOf(RangeError);
        const task = await store.create({ ttlMs: 1_000, principal: OWNER });
        now += 1_000;
        expect(await store.get(task.taskId, { principal: OWNER })).toBeUndefined();
        store.close();
        passedCases += 1;
    });



    it('reclaims a crashed worker lease and fences its stale completion after recovery', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-tasks-crash-recovery-'));
        directories.push(directory);
        chmodSync(directory, 0o700);
        const databasePath = join(directory, 'tasks.sqlite');
        const barrierPath = join(directory, 'allow-recovery-complete');
        const initialStore = openStore(databasePath);
        const task = await initialStore.create({ ttlMs: null, principal: OWNER });
        initialStore.close();
        chmodSync(databasePath, 0o600);

        const leaseMs = 300;
        const crashedWorker = worker('lease-abandon', databasePath, task.taskId, OWNER, [String(leaseMs)]);
        const crashedExit = waitForExit(crashedWorker);
        const initialClaim = await waitForJsonLine(crashedWorker);
        expect(initialClaim['status']).toBe('LEASE_CLAIMED');
        const staleLease = initialClaim['lease'] as TaskExecutionLease;
        expect(staleLease.fencingToken).toBe(1);
        expect(staleLease.attempt).toBe(1);

        // Simulate process death after the lease commit, before any completion write.
        expect(crashedWorker.kill('SIGKILL')).toBe(true);
        const killed = await crashedExit;
        expect(killed.code).toBeNull();
        expect(killed.signal).toBe('SIGKILL');

        await delay(leaseMs + 75);
        const recoveryWorker = worker(
            'lease-recover',
            databasePath,
            task.taskId,
            OWNER,
            ['2000', barrierPath]
        );
        const recoveryExit = waitForExit(recoveryWorker);
        const recoveryClaim = await waitForJsonLine(recoveryWorker);
        expect(recoveryClaim['status']).toBe('LEASE_CLAIMED');
        const currentLease = recoveryClaim['lease'] as TaskExecutionLease;
        expect(currentLease.fencingToken).toBeGreaterThan(staleLease.fencingToken);
        expect(currentLease.attempt).toBe(2);

        // A stale actor presenting the old generation cannot change state after recovery.
        const staleActor = openStore(databasePath);
        expect(await staleActor.updateStatusWithLease(
            staleLease,
            'late progress from crashed worker',
            { principal: OWNER }
        )).toBe(false);
        expect(await staleActor.completeWithLease(
            staleLease,
            { content: [{ type: 'text', text: 'stale-worker-must-not-win' }] },
            { principal: OWNER }
        )).toBe(false);
        expect(await staleActor.get(task.taskId, { principal: OWNER })).toMatchObject({
            status: 'working'
        });
        staleActor.close();

        writeFileSync(barrierPath, 'complete\\n', { mode: 0o600 });
        const recovered = await recoveryExit;
        expect(recovered.code, recovered.stderr).toBe(0);
        expect(lastJsonLine(recovered.stdout)).toMatchObject({
            status: 'RECOVERED',
            fencing_token: currentLease.fencingToken,
            attempt: 2
        });

        const finalStore = openStore(databasePath);
        expect(await finalStore.get(task.taskId, { principal: OWNER })).toMatchObject({
            status: 'completed',
            result: {
                content: [{ type: 'text', text: 'recovered-after-worker-crash' }]
            }
        });
        finalStore.close();
        passedCases += 1;
    });

    it('prevents early lease stealing, rejects expired heartbeats, and invalidates leases on cancellation', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-tasks-lease-state-'));
        directories.push(directory);
        const databasePath = join(directory, 'tasks.sqlite');
        let now = 1_800_000_000_000;
        const store = new SQLiteTaskStore(databasePath, {
            principalHmacKey: KEY,
            now: () => now
        });
        const task = await store.create({ ttlMs: null, principal: OWNER });

        const first = await store.claimLease(task.taskId, 'worker-a', { principal: OWNER }, 100);
        expect(first).toMatchObject({ fencingToken: 1, attempt: 1 });
        expect(await store.claimLease(task.taskId, 'worker-b', { principal: OWNER }, 100)).toBeUndefined();

        now += 50;
        const renewed = await store.renewLease(first!, { principal: OWNER }, 100);
        expect(renewed?.leaseUntil).toBe(now + 100);
        now += 101;
        expect(await store.renewLease(renewed!, { principal: OWNER }, 100)).toBeUndefined();
        expect(await store.updateStatusWithLease(
            renewed!,
            'expired worker should not update',
            { principal: OWNER }
        )).toBe(false);

        const replacement = await store.claimLease(task.taskId, 'worker-b', { principal: OWNER }, 100);
        expect(replacement).toMatchObject({ fencingToken: 2, attempt: 2 });
        expect(await store.completeWithLease(
            first!,
            { content: [{ type: 'text', text: 'old-token' }] },
            { principal: OWNER }
        )).toBe(false);
        expect(await store.updateStatusWithLease(
            replacement!,
            'owned by worker-b',
            { principal: OWNER }
        )).toBe(true);

        expect(await store.cancel(task.taskId, { principal: OWNER })).toBe(true);
        expect(await store.completeWithLease(
            replacement!,
            { content: [{ type: 'text', text: 'cancelled task cannot complete' }] },
            { principal: OWNER }
        )).toBe(false);
        expect(await store.get(task.taskId, { principal: OWNER })).toMatchObject({
            status: 'cancelled'
        });
        store.close();
        passedCases += 1;
    });




    it('adds lease columns when opening a database created by the previous TaskStore schema', async () => {
        const directory = mkdtempSync(join(tmpdir(), 'mcp-tasks-schema-upgrade-'));
        directories.push(directory);
        const databasePath = join(directory, 'tasks.sqlite');
        const legacy = new DatabaseSync(databasePath);
        legacy.exec(
            'CREATE TABLE mcp_tasks (' +
                'task_id TEXT PRIMARY KEY NOT NULL, ' +
                'principal_hash TEXT, context_json TEXT, client_capabilities_json TEXT, ' +
                "status TEXT NOT NULL CHECK (status IN ('working','input_required','completed','failed','cancelled')), " +
                'status_message TEXT, created_at INTEGER NOT NULL, last_updated_at INTEGER NOT NULL, ' +
                'ttl_ms INTEGER, poll_interval_ms INTEGER, pending_requests_json TEXT, ' +
                'pending_responses_json TEXT, input_responses_json TEXT, ' +
                "used_input_keys_json TEXT NOT NULL DEFAULT '[]', result_json TEXT, error_json TEXT" +
                ') STRICT;'
        );
        legacy.close();

        const upgraded = openStore(databasePath);
        const task = await upgraded.create({ ttlMs: null, principal: OWNER });
        const lease = await upgraded.claimLease(task.taskId, 'upgraded-worker', { principal: OWNER }, 500);
        expect(lease).toMatchObject({ fencingToken: 1, attempt: 1 });
        const inspect = new DatabaseSync(databasePath, { readOnly: true });
        const columns = inspect.prepare('PRAGMA table_info(mcp_tasks)').all() as Array<{ name: string }>;
        expect(columns.map(column => column.name)).toEqual(expect.arrayContaining([
            'worker_owner',
            'lease_until',
            'fencing_token',
            'attempt_count'
        ]));
        inspect.close();
        upgraded.close();
        passedCases += 1;
    });

    afterAll(() => {
        const outputPath = process.env['MCPRC_SQLITE_TASK_EVIDENCE_OUT'];
        if (outputPath === undefined) return;
        const packageMetadata = JSON.parse(
            readFileSync(new URL('../../../package.json', import.meta.url), 'utf8')
        ) as { version: string };
        const evidence = {
            format: 'mcp-context-lifecycle.sqlite-task-worker-evidence',
            schema_version: 1,
            status: passedCases === 6 ? 'PASS' : 'FAIL',
            test_case_count: 6,
            passed_case_count: passedCases,
            sdk_repository: 'modelcontextprotocol/typescript-sdk',
            sdk_commit: process.env['MCPRC_SDK_COMMIT'] ?? 'UNPINNED',
            sdk_package_version: packageMetadata.version,
            node_version: process.version,
            scenario: 'restart, principal isolation, first-answer-wins, lease expiry, fencing, SIGKILL recovery, legacy schema upgrade',
            source_sha256: {
                adapter: sha256File(ADAPTER_FILE),
                worker: sha256File(WORKER),
                test: sha256File(TEST_FILE)
            },
            limitations: [
                'SQLite file is shared by independent local processes on one host only.',
                'Leases and fencing cover TaskStore writes on one host, not a durable queue scheduler or worker supervisor.',
                'External side-effect sinks do not enforce the fencing token; exactly-once execution is not provided.',
                'Lease deadlines use local wall-clock time; clock jumps and skew are not qualified.',
                'The HMAC key is synthetic test material; production key rotation and secret retention are not implemented.',
                'The test does not establish multi-host or network-filesystem consistency.'
            ]
        };
        mkdirSync(dirname(outputPath), { recursive: true });
        writeFileSync(outputPath, JSON.stringify(evidence, null, 2) + String.fromCharCode(10), {
            encoding: 'utf8',
            mode: 0o600
        });
    });
});
