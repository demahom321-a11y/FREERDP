"""SQLite-backed, same-host multi-process context fencing and delivery intents.

This is a durable authority for processes sharing one local SQLite database.
It is not a distributed consensus system and must not be used over a network
filesystem or as a multi-host fencing service.
"""

from __future__ import annotations

import inspect
import json
import math
import os
import secrets
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeVar

from .context_fence import (
    ContextBinding,
    ContextEpochFence,
    ContextTransition,
    FenceDecision,
    FenceVerdict,
    OperationLease,
    ReleaseBoundary,
)

T = TypeVar("T")
DeliveryOutcome = Literal["sent", "unknown"]


@dataclass(frozen=True, slots=True)
class DeliveryIntent:
    """Opaque pointer to a result held by the host's protected result store."""

    delivery_id: str
    fence_key: str
    fence_id: str
    operation_id: str
    lease_id: str
    epoch: int
    invocation_id: str
    payload_ref: str
    worker_id: str
    claim_token: str


class ActiveDeliveryGateError(RuntimeError):
    """A session-bound send is active; a context transition must wait for settlement."""

    def __init__(self, delivery_id: str, expires_at: float) -> None:
        super().__init__(
            f"Context transition blocked by active delivery {delivery_id!r}; "
            f"retry after the send settles (lease expires at {expires_at:.3f})."
        )
        self.delivery_id = delivery_id
        self.expires_at = expires_at


class SQLiteContextEpochFence(ContextEpochFence):
    """Persistent Epoch authority shared by processes on one host.

    State transitions and delivery gates are serialized by SQLite write
    transactions. The implementation uses WAL, FULL synchronous durability,
    foreign keys, a busy timeout, and BEGIN IMMEDIATE for state-changing work.

    The database must reside on a local filesystem with reliable SQLite locking.
    Do not put it on NFS/SMB or share it between hosts. For multi-host use, replace
    this backend with a database/service that documents linearizable transactions.

    initial_binding is used only when this fence_key is first created. Existing
    rows win during process restart; reauthentication must call transition().
    """

    _SCHEMA_VERSION = 2

    def __init__(
        self,
        database: str | os.PathLike[str],
        initial_binding: ContextBinding,
        *,
        fence_key: str = "default",
        busy_timeout_seconds: float = 10.0,
        claim_ttl_seconds: float = 60.0,
        dispatch_lease_seconds: float = 30.0,
    ) -> None:
        if not isinstance(fence_key, str) or not fence_key.strip() or len(fence_key) > 512:
            raise ValueError("fence_key must be a non-empty string of at most 512 characters")
        if not math.isfinite(busy_timeout_seconds) or busy_timeout_seconds <= 0:
            raise ValueError("busy_timeout_seconds must be positive and finite")
        if not math.isfinite(claim_ttl_seconds) or claim_ttl_seconds <= 0:
            raise ValueError("claim_ttl_seconds must be positive and finite")
        if not math.isfinite(dispatch_lease_seconds) or dispatch_lease_seconds <= 0:
            raise ValueError("dispatch_lease_seconds must be positive and finite")

        raw_path = os.fspath(database)
        if raw_path == ":memory:" or raw_path.startswith("file::memory:"):
            raise ValueError("SQLiteContextEpochFence requires a persistent file database")
        self._database = str(Path(raw_path).expanduser().resolve())
        self._fence_key = fence_key
        self._busy_timeout_seconds = busy_timeout_seconds
        self._claim_ttl_seconds = claim_ttl_seconds
        self._dispatch_lease_seconds = dispatch_lease_seconds
        self._initialize(initial_binding)

    @staticmethod
    def _binding_json(binding: ContextBinding) -> str:
        return json.dumps(
            {
                "authorization_context_fingerprint": binding.authorization_context_fingerprint,
                "server_identity_fingerprint": binding.server_identity_fingerprint,
                "protocol_revision": binding.protocol_revision,
                "tool_catalog_fingerprint": binding.tool_catalog_fingerprint,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    @staticmethod
    def _binding_from_json(value: str) -> ContextBinding:
        decoded = json.loads(value)
        if not isinstance(decoded, dict):
            raise ValueError("stored context binding is not an object")
        return ContextBinding(
            authorization_context_fingerprint=decoded["authorization_context_fingerprint"],
            server_identity_fingerprint=decoded["server_identity_fingerprint"],
            protocol_revision=decoded["protocol_revision"],
            tool_catalog_fingerprint=decoded["tool_catalog_fingerprint"],
        )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self._database,
            timeout=self._busy_timeout_seconds,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {int(self._busy_timeout_seconds * 1000)}")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    def _initialize(self, initial_binding: ContextBinding) -> None:
        Path(self._database).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise RuntimeError(f"SQLite WAL mode unavailable (got {mode!r})")
            schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if schema_version > self._SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema {schema_version} is newer than supported "
                    f"schema {self._SCHEMA_VERSION}"
                )
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS mcp_fence_state (
                    fence_key TEXT PRIMARY KEY,
                    fence_id TEXT NOT NULL,
                    epoch INTEGER NOT NULL CHECK(epoch >= 1),
                    binding_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mcp_fence_leases (
                    fence_key TEXT NOT NULL,
                    operation_id TEXT NOT NULL,
                    lease_id TEXT NOT NULL,
                    fence_id TEXT NOT NULL,
                    epoch INTEGER NOT NULL,
                    binding_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending', 'settled', 'expired')),
                    created_at REAL NOT NULL,
                    finished_at REAL,
                    PRIMARY KEY (fence_key, lease_id),
                    FOREIGN KEY (fence_key) REFERENCES mcp_fence_state(fence_key)
                );

                CREATE UNIQUE INDEX IF NOT EXISTS mcp_fence_one_pending_operation
                    ON mcp_fence_leases(fence_key, operation_id)
                    WHERE status = 'pending';

                CREATE TABLE IF NOT EXISTS mcp_fence_deliveries (
                    delivery_id TEXT PRIMARY KEY,
                    fence_key TEXT NOT NULL,
                    fence_id TEXT NOT NULL,
                    operation_id TEXT NOT NULL,
                    lease_id TEXT NOT NULL,
                    epoch INTEGER NOT NULL,
                    binding_json TEXT NOT NULL,
                    invocation_id TEXT NOT NULL,
                    payload_ref TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(
                        status IN (
                            'pending', 'claimed', 'dispatching', 'sent', 'unknown', 'discarded'
                        )
                    ),
                    worker_id TEXT,
                    claim_token TEXT,
                    claim_expires_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE (fence_key, invocation_id),
                    FOREIGN KEY (fence_key) REFERENCES mcp_fence_state(fence_key)
                );

                CREATE INDEX IF NOT EXISTS mcp_fence_delivery_queue
                    ON mcp_fence_deliveries(fence_key, status, created_at);

                CREATE TABLE IF NOT EXISTS mcp_fence_dispatch_gates (
                    fence_key TEXT PRIMARY KEY,
                    delivery_id TEXT NOT NULL,
                    worker_id TEXT NOT NULL,
                    claim_token TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY (fence_key) REFERENCES mcp_fence_state(fence_key),
                    FOREIGN KEY (delivery_id) REFERENCES mcp_fence_deliveries(delivery_id)
                );
                """
            )
            connection.execute(f"PRAGMA user_version = {self._SCHEMA_VERSION}")
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT fence_key FROM mcp_fence_state WHERE fence_key = ?",
                (self._fence_key,),
            ).fetchone()
            if row is None:
                connection.execute(
                    """
                    INSERT INTO mcp_fence_state
                        (fence_key, fence_id, epoch, binding_json, updated_at)
                    VALUES (?, ?, 1, ?, ?)
                    """,
                    (
                        self._fence_key,
                        secrets.token_hex(16),
                        self._binding_json(initial_binding),
                        time.time(),
                    ),
                )
            connection.commit()

    def _state(self, connection: sqlite3.Connection) -> sqlite3.Row:
        row = connection.execute(
            "SELECT fence_id, epoch, binding_json FROM mcp_fence_state WHERE fence_key = ?",
            (self._fence_key,),
        ).fetchone()
        if row is None:
            raise RuntimeError("SQLite fence state disappeared")
        return row

    @property
    def dispatch_lease_seconds(self) -> float:
        return self._dispatch_lease_seconds

    @property
    def epoch(self) -> int:
        with closing(self._connect()) as connection:
            return int(self._state(connection)["epoch"])

    @property
    def binding(self) -> ContextBinding:
        with closing(self._connect()) as connection:
            return self._binding_from_json(self._state(connection)["binding_json"])

    @property
    def pending_count(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM mcp_fence_leases
                WHERE fence_key = ? AND status = 'pending'
                """,
                (self._fence_key,),
            ).fetchone()
            return int(row["count"])

    @property
    def pending_delivery_count(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM mcp_fence_deliveries
                WHERE fence_key = ? AND status IN ('pending', 'claimed')
                """,
                (self._fence_key,),
            ).fetchone()
            return int(row["count"])

    @property
    def dispatching_delivery_count(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM mcp_fence_deliveries
                WHERE fence_key = ? AND status = 'dispatching'
                """,
                (self._fence_key,),
            ).fetchone()
            return int(row["count"])

    @property
    def unknown_delivery_count(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM mcp_fence_deliveries
                WHERE fence_key = ? AND status = 'unknown'
                """,
                (self._fence_key,),
            ).fetchone()
            return int(row["count"])

    def _expire_dispatch_gate(
        self,
        connection: sqlite3.Connection,
        *,
        now: float,
    ) -> bool:
        """Retire an expired dispatch lease as unknown; never make it replayable."""
        gate = connection.execute(
            """
            SELECT delivery_id, worker_id, claim_token, expires_at
            FROM mcp_fence_dispatch_gates
            WHERE fence_key = ?
            """,
            (self._fence_key,),
        ).fetchone()
        if gate is None or float(gate["expires_at"]) > now:
            return False
        connection.execute(
            """
            UPDATE mcp_fence_deliveries
            SET status = 'unknown', updated_at = ?
            WHERE delivery_id = ? AND fence_key = ? AND status = 'dispatching'
              AND worker_id = ? AND claim_token = ?
            """,
            (
                now,
                gate["delivery_id"],
                self._fence_key,
                gate["worker_id"],
                gate["claim_token"],
            ),
        )
        connection.execute(
            """
            DELETE FROM mcp_fence_dispatch_gates
            WHERE fence_key = ? AND delivery_id = ? AND claim_token = ?
            """,
            (self._fence_key, gate["delivery_id"], gate["claim_token"]),
        )
        return True

    def _active_dispatch_gate(
        self,
        connection: sqlite3.Connection,
        *,
        now: float,
    ) -> sqlite3.Row | None:
        self._expire_dispatch_gate(connection, now=now)
        return connection.execute(
            """
            SELECT delivery_id, worker_id, claim_token, expires_at
            FROM mcp_fence_dispatch_gates
            WHERE fence_key = ?
            """,
            (self._fence_key,),
        ).fetchone()

    def transition(self, new_binding: ContextBinding) -> ContextTransition:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._state(connection)
            old_binding = self._binding_from_json(row["binding_json"])
            old_epoch = int(row["epoch"])
            changed = old_binding.changed_dimensions(new_binding)
            current_epoch = old_epoch
            if changed:
                now = time.time()
                gate = self._active_dispatch_gate(connection, now=now)
                if gate is not None:
                    connection.rollback()
                    raise ActiveDeliveryGateError(
                        str(gate["delivery_id"]),
                        float(gate["expires_at"]),
                    )
                current_epoch += 1
                connection.execute(
                    """
                    UPDATE mcp_fence_state
                    SET epoch = ?, binding_json = ?, updated_at = ?
                    WHERE fence_key = ?
                    """,
                    (
                        current_epoch,
                        self._binding_json(new_binding),
                        time.time(),
                        self._fence_key,
                    ),
                )
            connection.commit()
            return ContextTransition(
                changed=bool(changed),
                previous_epoch=old_epoch,
                current_epoch=current_epoch,
                changed_dimensions=changed,
            )

    def begin_operation(self, operation_id: str) -> OperationLease:
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ValueError("operation_id must be a non-empty string")
        now = time.time()
        lease_id = secrets.token_hex(16)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            state = self._state(connection)
            binding_json = state["binding_json"]
            try:
                connection.execute(
                    """
                    INSERT INTO mcp_fence_leases
                        (fence_key, operation_id, lease_id, fence_id, epoch,
                         binding_json, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        self._fence_key,
                        operation_id,
                        lease_id,
                        state["fence_id"],
                        int(state["epoch"]),
                        binding_json,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ValueError(f"operation_id is already pending: {operation_id}") from exc
            connection.commit()
        return OperationLease(
            operation_id=operation_id,
            lease_id=lease_id,
            fence_id=state["fence_id"],
            epoch=int(state["epoch"]),
            binding=self._binding_from_json(binding_json),
        )

    def _lease_row(
        self,
        connection: sqlite3.Connection,
        lease: OperationLease,
    ) -> tuple[sqlite3.Row, sqlite3.Row] | None:
        state = self._state(connection)
        stored = connection.execute(
            """
            SELECT operation_id, lease_id, fence_id, epoch, binding_json, status
            FROM mcp_fence_leases
            WHERE fence_key = ? AND operation_id = ? AND lease_id = ?
            """,
            (self._fence_key, lease.operation_id, lease.lease_id),
        ).fetchone()
        if stored is None:
            return None
        return state, stored

    def _verdict(
        self,
        connection: sqlite3.Connection,
        lease: OperationLease,
        boundary: ReleaseBoundary,
    ) -> FenceVerdict:
        pair = self._lease_row(connection, lease)
        current_epoch = int(self._state(connection)["epoch"])
        if pair is None:
            return FenceVerdict(
                FenceDecision.UNKNOWN_OPERATION,
                boundary,
                lease.operation_id,
                lease.epoch,
                current_epoch,
                ("lease_unknown_or_already_settled",),
            )
        state, stored = pair
        if (
            stored["status"] != "pending"
            or stored["fence_id"] != state["fence_id"]
            or lease.fence_id != state["fence_id"]
            or stored["lease_id"] != lease.lease_id
            or int(stored["epoch"]) != lease.epoch
            or stored["binding_json"] != self._binding_json(lease.binding)
        ):
            return FenceVerdict(
                FenceDecision.UNKNOWN_OPERATION,
                boundary,
                lease.operation_id,
                lease.epoch,
                current_epoch,
                ("lease_unknown_or_already_settled",),
            )

        current_binding = self._binding_from_json(state["binding_json"])
        changed = lease.binding.changed_dimensions(current_binding)
        reasons = list(changed)
        if lease.epoch != current_epoch:
            reasons.append("epoch_advanced")
        return FenceVerdict(
            FenceDecision.DROP_STALE if reasons else FenceDecision.ALLOW,
            boundary,
            lease.operation_id,
            lease.epoch,
            current_epoch,
            tuple(reasons),
        )

    @staticmethod
    def _validate_boundary(boundary: str) -> None:
        if boundary not in ("request_dispatch", "cache_write", "result_delivery"):
            raise ValueError(f"unsupported release boundary: {boundary!r}")

    def authorize_release(
        self,
        lease: OperationLease,
        *,
        boundary: ReleaseBoundary,
    ) -> FenceVerdict:
        self._validate_boundary(boundary)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN")
            verdict = self._verdict(connection, lease, boundary)
            connection.commit()
            return verdict

    def commit_if_current(
        self,
        lease: OperationLease,
        *,
        boundary: Literal["request_dispatch", "cache_write", "result_delivery"],
        commit: Callable[[], T],
    ) -> tuple[FenceVerdict, T | None]:
        self._validate_boundary(boundary)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            verdict = self._verdict(connection, lease, boundary)
            if not verdict.allowed:
                connection.rollback()
                return verdict, None
            try:
                result = commit()
                if inspect.isawaitable(result):
                    close = getattr(result, "close", None)
                    if callable(close):
                        close()
                    raise TypeError("commit callback must be synchronous and local")
                connection.commit()
                return verdict, result
            except BaseException:
                connection.rollback()
                raise

    def finish_operation(self, lease: OperationLease) -> bool:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE mcp_fence_leases
                SET status = 'settled', finished_at = ?
                WHERE fence_key = ? AND operation_id = ? AND lease_id = ? AND status = 'pending'
                """,
                (time.time(), self._fence_key, lease.operation_id, lease.lease_id),
            )
            connection.commit()
            return cursor.rowcount == 1

    def enqueue_delivery(
        self,
        lease: OperationLease,
        *,
        invocation_id: str,
        payload_ref: str,
    ) -> tuple[FenceVerdict, str | None]:
        """Enqueue an opaque payload reference only when the operation is current.

        The payload itself is never persisted. Store it in the host's protected
        result store and pass only its opaque reference here.
        """
        if not isinstance(invocation_id, str) or not invocation_id.strip():
            raise ValueError("invocation_id must be a non-empty string")
        if not isinstance(payload_ref, str) or not payload_ref.strip() or len(payload_ref) > 2048:
            raise ValueError(
                "payload_ref must be a non-empty opaque reference of at most 2048 chars"
            )

        delivery_id = secrets.token_hex(16)
        now = time.time()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            verdict = self._verdict(connection, lease, "result_delivery")
            if not verdict.allowed:
                connection.rollback()
                return verdict, None
            try:
                connection.execute(
                    """
                    INSERT INTO mcp_fence_deliveries
                        (delivery_id, fence_key, fence_id, operation_id, lease_id,
                         epoch, binding_json, invocation_id, payload_ref, status,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (
                        delivery_id,
                        self._fence_key,
                        lease.fence_id,
                        lease.operation_id,
                        lease.lease_id,
                        lease.epoch,
                        self._binding_json(lease.binding),
                        invocation_id,
                        payload_ref,
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ValueError(f"invocation_id is already queued: {invocation_id}") from exc
            connection.commit()
        return verdict, delivery_id

    def claim_delivery(self, worker_id: str) -> DeliveryIntent | None:
        """Claim one current queue entry; expired, not-yet-dispatching claims are reclaimable."""
        if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 256:
            raise ValueError("worker_id must be a non-empty string of at most 256 chars")
        now = time.time()
        claim_token = secrets.token_hex(16)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            gate = self._active_dispatch_gate(connection, now=now)
            if gate is not None:
                connection.commit()
                return None
            connection.execute(
                """
                UPDATE mcp_fence_deliveries
                SET status = 'pending', worker_id = NULL, claim_token = NULL,
                    claim_expires_at = NULL, updated_at = ?
                WHERE fence_key = ? AND status = 'claimed' AND claim_expires_at <= ?
                """,
                (now, self._fence_key, now),
            )
            state = self._state(connection)
            candidates = connection.execute(
                """
                SELECT delivery_id, fence_id, operation_id, lease_id, epoch,
                       binding_json, invocation_id, payload_ref
                FROM mcp_fence_deliveries
                WHERE fence_key = ? AND status = 'pending'
                ORDER BY created_at, delivery_id
                LIMIT 64
                """,
                (self._fence_key,),
            ).fetchall()

            current_binding = self._binding_from_json(state["binding_json"])
            for row in candidates:
                saved_binding = self._binding_from_json(row["binding_json"])
                stale = (
                    row["fence_id"] != state["fence_id"]
                    or int(row["epoch"]) != int(state["epoch"])
                    or bool(saved_binding.changed_dimensions(current_binding))
                )
                if stale:
                    connection.execute(
                        """
                        UPDATE mcp_fence_deliveries
                        SET status = 'discarded', updated_at = ?
                        WHERE delivery_id = ? AND status = 'pending'
                        """,
                        (now, row["delivery_id"]),
                    )
                    continue

                expires = now + self._claim_ttl_seconds
                connection.execute(
                    """
                    UPDATE mcp_fence_deliveries
                    SET status = 'claimed', worker_id = ?, claim_token = ?,
                        claim_expires_at = ?, updated_at = ?
                    WHERE delivery_id = ? AND status = 'pending'
                    """,
                    (worker_id, claim_token, expires, now, row["delivery_id"]),
                )
                connection.commit()
                return DeliveryIntent(
                    delivery_id=row["delivery_id"],
                    fence_key=self._fence_key,
                    fence_id=row["fence_id"],
                    operation_id=row["operation_id"],
                    lease_id=row["lease_id"],
                    epoch=int(row["epoch"]),
                    invocation_id=row["invocation_id"],
                    payload_ref=row["payload_ref"],
                    worker_id=worker_id,
                    claim_token=claim_token,
                )

            connection.commit()
            return None

    def begin_delivery(self, intent: DeliveryIntent) -> FenceVerdict:
        """Linearize dispatch authorization; a prior transition makes the intent stale."""
        if intent.fence_key != self._fence_key:
            return FenceVerdict(
                FenceDecision.UNKNOWN_OPERATION,
                "result_delivery",
                intent.operation_id,
                intent.epoch,
                self.epoch,
                ("delivery_belongs_to_another_fence",),
            )
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            state = self._state(connection)
            row = connection.execute(
                """
                SELECT fence_id, operation_id, lease_id, epoch, binding_json,
                       status, worker_id, claim_token, claim_expires_at
                FROM mcp_fence_deliveries
                WHERE delivery_id = ? AND fence_key = ?
                """,
                (intent.delivery_id, self._fence_key),
            ).fetchone()
            current_epoch = int(state["epoch"])
            if row is None:
                connection.rollback()
                return FenceVerdict(
                    FenceDecision.UNKNOWN_OPERATION,
                    "result_delivery",
                    intent.operation_id,
                    intent.epoch,
                    current_epoch,
                    ("delivery_unknown",),
                )
            if (
                row["status"] == "claimed"
                and row["claim_token"] == intent.claim_token
                and row["claim_expires_at"] is not None
                and float(row["claim_expires_at"]) <= time.time()
            ):
                connection.execute(
                    """
                    UPDATE mcp_fence_deliveries
                    SET status = 'pending', worker_id = NULL, claim_token = NULL,
                        claim_expires_at = NULL, updated_at = ?
                    WHERE delivery_id = ? AND status = 'claimed' AND claim_token = ?
                    """,
                    (time.time(), intent.delivery_id, intent.claim_token),
                )
                connection.commit()
                return FenceVerdict(
                    FenceDecision.UNKNOWN_OPERATION,
                    "result_delivery",
                    intent.operation_id,
                    intent.epoch,
                    current_epoch,
                    ("delivery_claim_expired",),
                )
            if (
                row["status"] != "claimed"
                or row["worker_id"] != intent.worker_id
                or row["claim_token"] != intent.claim_token
                or row["lease_id"] != intent.lease_id
                or row["operation_id"] != intent.operation_id
                or row["fence_id"] != intent.fence_id
                or int(row["epoch"]) != intent.epoch
            ):
                connection.rollback()
                return FenceVerdict(
                    FenceDecision.UNKNOWN_OPERATION,
                    "result_delivery",
                    intent.operation_id,
                    intent.epoch,
                    current_epoch,
                    ("delivery_claim_lost_or_mismatched",),
                )

            saved_binding = self._binding_from_json(row["binding_json"])
            current_binding = self._binding_from_json(state["binding_json"])
            changed = saved_binding.changed_dimensions(current_binding)
            reasons = list(changed)
            if int(row["epoch"]) != current_epoch:
                reasons.append("epoch_advanced")
            if row["fence_id"] != state["fence_id"]:
                reasons.append("fence_recreated")

            if reasons:
                connection.execute(
                    """
                    UPDATE mcp_fence_deliveries
                    SET status = 'discarded', updated_at = ?
                    WHERE delivery_id = ? AND status = 'claimed' AND claim_token = ?
                    """,
                    (time.time(), intent.delivery_id, intent.claim_token),
                )
                connection.commit()
                return FenceVerdict(
                    FenceDecision.DROP_STALE,
                    "result_delivery",
                    intent.operation_id,
                    intent.epoch,
                    current_epoch,
                    tuple(reasons),
                )

            gate = self._active_dispatch_gate(connection, now=time.time())
            if gate is not None:
                connection.rollback()
                raise ActiveDeliveryGateError(
                    str(gate["delivery_id"]),
                    float(gate["expires_at"]),
                )

            now = time.time()
            expires_at = now + self._dispatch_lease_seconds
            connection.execute(
                """
                INSERT INTO mcp_fence_dispatch_gates
                    (fence_key, delivery_id, worker_id, claim_token, expires_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    self._fence_key,
                    intent.delivery_id,
                    intent.worker_id,
                    intent.claim_token,
                    expires_at,
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE mcp_fence_deliveries
                SET status = 'dispatching', claim_expires_at = NULL, updated_at = ?
                WHERE delivery_id = ? AND status = 'claimed' AND claim_token = ?
                """,
                (now, intent.delivery_id, intent.claim_token),
            )
            connection.commit()
            return FenceVerdict(
                FenceDecision.ALLOW,
                "result_delivery",
                intent.operation_id,
                intent.epoch,
                current_epoch,
                (),
            )

    def finish_delivery(self, intent: DeliveryIntent, *, outcome: DeliveryOutcome) -> bool:
        """Settle a dispatch attempt; ambiguous sends become unknown and are never replayed."""
        if outcome not in ("sent", "unknown"):
            raise ValueError("delivery outcome must be 'sent' or 'unknown'")
        if intent.fence_key != self._fence_key:
            return False
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            gate = connection.execute(
                """
                SELECT expires_at FROM mcp_fence_dispatch_gates
                WHERE fence_key = ? AND delivery_id = ?
                  AND worker_id = ? AND claim_token = ?
                """,
                (
                    self._fence_key,
                    intent.delivery_id,
                    intent.worker_id,
                    intent.claim_token,
                ),
            ).fetchone()
            now = time.time()
            if gate is None or float(gate["expires_at"]) <= now:
                self._expire_dispatch_gate(connection, now=now)
                connection.commit()
                return False
            cursor = connection.execute(
                """
                UPDATE mcp_fence_deliveries
                SET status = ?, updated_at = ?
                WHERE delivery_id = ? AND fence_key = ? AND status = 'dispatching'
                  AND worker_id = ? AND claim_token = ? AND operation_id = ?
                  AND lease_id = ? AND epoch = ? AND fence_id = ?
                """,
                (
                    outcome,
                    now,
                    intent.delivery_id,
                    self._fence_key,
                    intent.worker_id,
                    intent.claim_token,
                    intent.operation_id,
                    intent.lease_id,
                    intent.epoch,
                    intent.fence_id,
                ),
            )
            if cursor.rowcount == 1:
                connection.execute(
                    """
                    DELETE FROM mcp_fence_dispatch_gates
                    WHERE fence_key = ? AND delivery_id = ?
                      AND worker_id = ? AND claim_token = ?
                    """,
                    (
                        self._fence_key,
                        intent.delivery_id,
                        intent.worker_id,
                        intent.claim_token,
                    ),
                )
            connection.commit()
            return cursor.rowcount == 1

    def renew_delivery_dispatch(
        self,
        intent: DeliveryIntent,
        *,
        lease_seconds: float | None = None,
    ) -> bool:
        """Extend an active gate while the host's awaited send is still in progress."""
        duration = self._dispatch_lease_seconds if lease_seconds is None else lease_seconds
        if (
            isinstance(duration, bool)
            or not isinstance(duration, int | float)
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise ValueError("lease_seconds must be a positive finite number")
        if intent.fence_key != self._fence_key:
            return False
        now = time.time()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            gate = connection.execute(
                """
                SELECT expires_at FROM mcp_fence_dispatch_gates
                WHERE fence_key = ? AND delivery_id = ?
                  AND worker_id = ? AND claim_token = ?
                """,
                (
                    self._fence_key,
                    intent.delivery_id,
                    intent.worker_id,
                    intent.claim_token,
                ),
            ).fetchone()
            if gate is None or float(gate["expires_at"]) <= now:
                self._expire_dispatch_gate(connection, now=now)
                connection.commit()
                return False
            connection.execute(
                """
                UPDATE mcp_fence_dispatch_gates
                SET expires_at = ?, updated_at = ?
                WHERE fence_key = ? AND delivery_id = ?
                  AND worker_id = ? AND claim_token = ?
                """,
                (
                    now + duration,
                    now,
                    self._fence_key,
                    intent.delivery_id,
                    intent.worker_id,
                    intent.claim_token,
                ),
            )
            connection.commit()
            return True

    def abandon_delivery_claim(self, intent: DeliveryIntent) -> bool:
        """Release a pre-dispatch claim when payload resolution fails before any send."""
        if intent.fence_key != self._fence_key:
            return False
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE mcp_fence_deliveries
                SET status = 'pending', worker_id = NULL, claim_token = NULL,
                    claim_expires_at = NULL, updated_at = ?
                WHERE fence_key = ? AND delivery_id = ? AND status = 'claimed'
                  AND worker_id = ? AND claim_token = ?
                """,
                (
                    time.time(),
                    self._fence_key,
                    intent.delivery_id,
                    intent.worker_id,
                    intent.claim_token,
                ),
            )
            connection.commit()
            return cursor.rowcount == 1

    def reconcile_stuck_dispatches(self, *, older_than_seconds: float) -> int:
        """Mark old dispatching rows unknown without ever making them replayable.

        Call this from an operator-controlled maintenance job. The age threshold
        is an ambiguity threshold, not proof that the worker stopped or that no
        bytes reached the recipient. A late worker's finish_delivery call will
        fail after the row is marked unknown.
        """
        if (
            isinstance(older_than_seconds, bool)
            or not isinstance(older_than_seconds, int | float)
            or not math.isfinite(older_than_seconds)
            or older_than_seconds <= 0
        ):
            raise ValueError("older_than_seconds must be a positive finite number")

        cutoff = time.time() - older_than_seconds
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            stale_gates = connection.execute(
                """
                SELECT gate.delivery_id, gate.worker_id, gate.claim_token
                FROM mcp_fence_dispatch_gates AS gate
                JOIN mcp_fence_deliveries AS delivery
                  ON delivery.delivery_id = gate.delivery_id
                WHERE gate.fence_key = ?
                  AND (
                      gate.expires_at <= ?
                      OR delivery.updated_at <= ?
                  )
                """,
                (self._fence_key, now, cutoff),
            ).fetchall()
            for gate in stale_gates:
                connection.execute(
                    """
                    UPDATE mcp_fence_deliveries
                    SET status = 'unknown', updated_at = ?
                    WHERE delivery_id = ? AND fence_key = ? AND status = 'dispatching'
                      AND worker_id = ? AND claim_token = ?
                    """,
                    (
                        now,
                        gate["delivery_id"],
                        self._fence_key,
                        gate["worker_id"],
                        gate["claim_token"],
                    ),
                )
                connection.execute(
                    """
                    DELETE FROM mcp_fence_dispatch_gates
                    WHERE fence_key = ? AND delivery_id = ? AND claim_token = ?
                    """,
                    (self._fence_key, gate["delivery_id"], gate["claim_token"]),
                )

            cursor = connection.execute(
                """
                UPDATE mcp_fence_deliveries
                SET status = 'unknown', updated_at = ?
                WHERE fence_key = ? AND status = 'dispatching' AND updated_at <= ?
                  AND NOT EXISTS (
                      SELECT 1 FROM mcp_fence_dispatch_gates AS gate
                      WHERE gate.fence_key = mcp_fence_deliveries.fence_key
                        AND gate.delivery_id = mcp_fence_deliveries.delivery_id
                  )
                """,
                (now, self._fence_key, cutoff),
            )
            connection.commit()
            return len(stale_gates) + cursor.rowcount

    def delivery_status(self, delivery_id: str) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT status FROM mcp_fence_deliveries
                WHERE fence_key = ? AND delivery_id = ?
                """,
                (self._fence_key, delivery_id),
            ).fetchone()
            return None if row is None else str(row["status"])


    @staticmethod
    def _validate_recipient_scope(invocation_id: str, epoch: int) -> None:
        if (
            not isinstance(invocation_id, str)
            or not invocation_id.strip()
            or len(invocation_id) > 512
        ):
            raise ValueError("invocation_id must be a non-empty string of at most 512 characters")
        if isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 1:
            raise ValueError("recipient epoch must be a positive integer")

    def _recipient_result_verdict(
        self,
        connection: sqlite3.Connection,
        *,
        invocation_id: str,
        epoch: int,
        expected_invocation_id: str,
        expected_epoch: int,
        purpose: Literal["publish", "consume"],
    ) -> FenceVerdict:
        state = self._state(connection)
        current_epoch = int(state["epoch"])
        if invocation_id != expected_invocation_id:
            return FenceVerdict(
                FenceDecision.DROP_STALE,
                "result_delivery",
                "recipient",
                epoch,
                current_epoch,
                ("invocation_id_mismatch",),
            )
        if epoch != expected_epoch:
            return FenceVerdict(
                FenceDecision.DROP_STALE,
                "result_delivery",
                invocation_id,
                epoch,
                current_epoch,
                ("recipient_epoch_mismatch",),
            )

        row = connection.execute(
            """
            SELECT delivery_id, operation_id, fence_id, epoch, binding_json, invocation_id,
                   status, worker_id, claim_token
            FROM mcp_fence_deliveries
            WHERE fence_key = ? AND invocation_id = ?
            """,
            (self._fence_key, invocation_id),
        ).fetchone()
        if row is None:
            return FenceVerdict(
                FenceDecision.UNKNOWN_OPERATION,
                "result_delivery",
                invocation_id,
                epoch,
                current_epoch,
                ("recipient_delivery_unknown",),
            )

        expected_status = "dispatching" if purpose == "publish" else "sent"
        if row["status"] != expected_status:
            return FenceVerdict(
                FenceDecision.UNKNOWN_OPERATION,
                "result_delivery",
                str(row["operation_id"]),
                epoch,
                current_epoch,
                (f"recipient_delivery_not_{expected_status}",),
            )
        if int(row["epoch"]) != epoch or row["invocation_id"] != invocation_id:
            return FenceVerdict(
                FenceDecision.UNKNOWN_OPERATION,
                "result_delivery",
                str(row["operation_id"]),
                epoch,
                current_epoch,
                ("recipient_delivery_binding_mismatch",),
            )

        saved_binding = self._binding_from_json(row["binding_json"])
        current_binding = self._binding_from_json(state["binding_json"])
        stale_reasons = list(saved_binding.changed_dimensions(current_binding))
        if int(row["epoch"]) != current_epoch:
            stale_reasons.append("epoch_advanced")
        if row["fence_id"] != state["fence_id"]:
            stale_reasons.append("fence_recreated")
        if stale_reasons:
            return FenceVerdict(
                FenceDecision.DROP_STALE,
                "result_delivery",
                str(row["operation_id"]),
                epoch,
                current_epoch,
                tuple(stale_reasons),
            )

        if purpose == "publish":
            gate = self._active_dispatch_gate(connection, now=time.time())
            if (
                gate is None
                or gate["delivery_id"] != row["delivery_id"]
                or gate["worker_id"] != row["worker_id"]
                or gate["claim_token"] != row["claim_token"]
            ):
                return FenceVerdict(
                    FenceDecision.UNKNOWN_OPERATION,
                    "result_delivery",
                    str(row["operation_id"]),
                    epoch,
                    current_epoch,
                    ("recipient_dispatch_gate_missing_or_expired",),
                )

        return FenceVerdict(
            FenceDecision.ALLOW,
            "result_delivery",
            str(row["operation_id"]),
            epoch,
            current_epoch,
            (),
        )

    def authorize_recipient_publication(
        self,
        *,
        invocation_id: str,
        epoch: int,
        expected_invocation_id: str,
        expected_epoch: int,
    ) -> FenceVerdict:
        """Authorize a synchronous mailbox enqueue under the active dispatch gate.

        The caller must enqueue into its invocation-local mailbox immediately
        after this method returns, without awaiting or performing network I/O.
        The dispatch gate remains active until the dispatcher settles the send,
        so a context transition cannot interleave with that local enqueue.
        """
        self._validate_recipient_scope(invocation_id, epoch)
        self._validate_recipient_scope(expected_invocation_id, expected_epoch)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            verdict = self._recipient_result_verdict(
                connection,
                invocation_id=invocation_id,
                epoch=epoch,
                expected_invocation_id=expected_invocation_id,
                expected_epoch=expected_epoch,
                purpose="publish",
            )
            connection.commit()
            return verdict

    def authorize_recipient_consumption(
        self,
        *,
        invocation_id: str,
        epoch: int,
        expected_invocation_id: str,
        expected_epoch: int,
    ) -> FenceVerdict:
        """Authorize one final mailbox read after the delivery settled as sent.

        The check is serialized with context transitions. A result published
        before an A -> B -> A transition cannot be consumed under the later
        epoch, even when the non-secret context fingerprint returns to A.
        """
        self._validate_recipient_scope(invocation_id, epoch)
        self._validate_recipient_scope(expected_invocation_id, expected_epoch)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            verdict = self._recipient_result_verdict(
                connection,
                invocation_id=invocation_id,
                epoch=epoch,
                expected_invocation_id=expected_invocation_id,
                expected_epoch=expected_epoch,
                purpose="consume",
            )
            connection.commit()
            return verdict
