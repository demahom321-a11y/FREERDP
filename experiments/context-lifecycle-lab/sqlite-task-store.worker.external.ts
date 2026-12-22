import { existsSync } from 'node:fs';

import type { InputRequests } from '@modelcontextprotocol/core-internal';

import { SQLiteTaskStore } from './sqlite-task-store.external';

const [mode, databasePath, taskId, principal, ...args] = process.argv.slice(2);
const encodedKey = process.env.MCPRC_TASK_HMAC_KEY;
if (!mode || !databasePath || !taskId || !principal || !encodedKey) {
    throw new Error('worker requires mode, database path, task id, principal and HMAC key');
}

const key = Buffer.from(encodedKey, 'base64');
const store = new SQLiteTaskStore(databasePath, { principalHmacKey: key });
const access = { principal };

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



async function abandonLease(): Promise<void> {
    const leaseMs = Number(args[0] ?? '300');
    const workerId = 'crashed-worker-' + process.pid;
    const lease = await store.claimLease(taskId, workerId, access, leaseMs);
    if (lease === undefined) throw new Error('crash worker could not claim task lease');
    process.stdout.write(JSON.stringify({ status: 'LEASE_CLAIMED', lease }) + '\n');
    // Keep an event-loop handle alive until the harness kills this process.
    setInterval(() => undefined, 60_000);
}

async function recoverLease(): Promise<void> {
    const leaseMs = Number(args[0] ?? '2000');
    const barrierPath = args[1];
    if (!barrierPath) throw new Error('recovery worker requires a completion barrier path');
    const workerId = 'recovery-worker-' + process.pid;
    const lease = await store.claimLease(taskId, workerId, access, leaseMs);
    if (lease === undefined) throw new Error('recovery worker could not reclaim expired task');
    process.stdout.write(JSON.stringify({ status: 'LEASE_CLAIMED', lease }) + '\n');

    for (let attempt = 0; attempt < 800 && !existsSync(barrierPath); attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 10));
    }
    if (!existsSync(barrierPath)) throw new Error('recovery completion barrier was not released');
    const completed = await store.completeWithLease(
        lease,
        { content: [{ type: 'text', text: 'recovered-after-worker-crash' }] },
        access
    );
    if (!completed) throw new Error('recovery worker lost its current fencing token');
    process.stdout.write(JSON.stringify({
        status: 'RECOVERED',
        fencing_token: lease.fencingToken,
        attempt: lease.attempt
    }) + '\n');
}

async function ownerLifecycle(): Promise<void> {
    const initial = await store.get(taskId, access);
    if (initial === undefined || initial.status !== 'working') {
        throw new Error('owner worker could not read the committed task');
    }
    const lease = await store.claimLease(taskId, 'approval-owner-' + process.pid, access, 30_000);
    if (lease === undefined) throw new Error('owner worker could not claim the task lease');
    const requested = await store.requestInputWithLease(lease, approvalRequest, access);
    if (!requested) throw new Error('owner worker lost its lease before requesting input');
    process.stdout.write('READY\n');

    for (let attempt = 0; attempt < 400; attempt += 1) {
        const current = await store.get(taskId, access);
        if (current === undefined) throw new Error('task disappeared while owner worker was active');
        if (current.status === 'cancelled' || current.status === 'failed') {
            throw new Error('task became terminal before owner update');
        }
        if (current.status === 'working') {
            const responses = await store.takeInputResponsesWithLease(lease, access);
            const choice = responses?.approval;
            if (choice === undefined) {
                await new Promise(resolve => setTimeout(resolve, 25));
                continue;
            }
            if (
                choice.action !== 'accept' ||
                choice.content?.['choice'] !== 'approved-by-owner'
            ) {
                throw new Error('owner worker did not receive the expected durable response');
            }
            const completed = await store.completeWithLease(lease, {
                content: [{ type: 'text', text: 'completed:' + choice.content['choice'] }]
            }, access);
            if (!completed) throw new Error('owner worker lost its fencing token before completion');
            process.stdout.write(JSON.stringify({ status: 'COMPLETED', choice: choice.content['choice'] }) + '\n');
            return;
        }
        await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw new Error('owner worker timed out waiting for the durable task update');
}
async function foreignProbe(): Promise<void> {
    const read = await store.get(taskId, access);
    const updated = await store.update(
        taskId,
        { approval: { action: 'accept', content: { choice: 'forged-by-foreign-worker' } } },
        access
    );
    const cancelled = await store.cancel(taskId, access);
    if (read !== undefined || updated !== false || cancelled !== false) {
        throw new Error('foreign worker accessed or mutated an owner task');
    }
    process.stdout.write(JSON.stringify({
        status: 'DENIED',
        get_hidden: read === undefined,
        update_denied: updated === false,
        cancel_denied: cancelled === false
    }) + '\n');
}

async function raceUpdate(): Promise<void> {
    const barrierPath = args[0];
    const value = process.env.MCPRC_RACE_VALUE;
    if (!barrierPath || !value) throw new Error('race worker requires barrier path and value');
    process.stdout.write('READY\n');
    for (let attempt = 0; attempt < 800 && !existsSync(barrierPath); attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 10));
    }
    if (!existsSync(barrierPath)) throw new Error('race start barrier was not released');
    const accepted = await store.update(
        taskId,
        { approval: { action: 'accept', content: { choice: value } } },
        access
    );
    process.stdout.write(JSON.stringify({ status: 'UPDATED', accepted, value }) + '\n');
}

try {
    if (mode === 'owner') await ownerLifecycle();
    else if (mode === 'foreign') await foreignProbe();
    else if (mode === 'race-update') await raceUpdate();
    else if (mode === 'lease-abandon') await abandonLease();
    else if (mode === 'lease-recover') await recoverLease();
    else throw new Error('unsupported worker mode: ' + mode);
} catch (error) {
    process.stderr.write((error instanceof Error ? error.stack : String(error)) + '\n');
    process.exitCode = 1;
} finally {
    store.close();
}
