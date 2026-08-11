from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Protocol
from uuid import UUID

import psycopg
from fbm_common.finance_dto import TeamCostSummary

from .crypto import EncryptedRecord, EnvelopeKey, create_envelope_key
from .policies import FinancePolicy


def _as_bytes(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    raise TypeError("database returned a non-binary finance value")


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    id: UUID
    product_id: UUID
    period: date
    policy_version_id: UUID
    encrypted: EncryptedRecord
    team_summary: TeamCostSummary
    contributor_count: int
    actor_user_id: UUID
    reason: str
    checksum: str
    status: str = "DRAFT"
    created_at: datetime | None = None
    approved_at: datetime | None = None


class FinanceRepository(Protocol):
    def list_envelope_keys(self) -> dict[int, EnvelopeKey]: ...

    def add_envelope_key(self, key: EnvelopeKey) -> None: ...

    def active_policy(self) -> FinancePolicy: ...

    def insert_snapshot(self, snapshot: SnapshotRecord) -> None: ...

    def approve_snapshot(self, snapshot_id: UUID) -> SnapshotRecord: ...

    def get_snapshot(self, snapshot_id: UUID) -> SnapshotRecord: ...

    def get_approved_snapshot(self, product_id: UUID, period: date) -> SnapshotRecord: ...

    def register_probe(
        self,
        actor_user_id: UUID,
        product_id: UUID,
        period: date,
        query_fingerprint: str,
    ) -> tuple[int, int]: ...

    def list_approved_snapshots(self) -> list[SnapshotRecord]: ...


class InMemoryFinanceRepository:
    def __init__(self, policy: FinancePolicy) -> None:
        self._policy = policy
        self._keys: dict[int, EnvelopeKey] = {}
        self._snapshots: dict[UUID, SnapshotRecord] = {}
        self._probes: list[tuple[UUID, str, datetime]] = []

    def list_envelope_keys(self) -> dict[int, EnvelopeKey]:
        return dict(self._keys)

    def add_envelope_key(self, key: EnvelopeKey) -> None:
        if key.version in self._keys:
            raise ValueError("key version already exists")
        self._keys[key.version] = key

    def active_policy(self) -> FinancePolicy:
        return self._policy

    def insert_snapshot(self, snapshot: SnapshotRecord) -> None:
        if snapshot.id in self._snapshots:
            raise ValueError("snapshot already exists")
        self._snapshots[snapshot.id] = replace(
            snapshot,
            created_at=snapshot.created_at or datetime.now(UTC),
        )

    def approve_snapshot(self, snapshot_id: UUID) -> SnapshotRecord:
        snapshot = self.get_snapshot(snapshot_id)
        if snapshot.status != "DRAFT":
            raise ValueError("approved snapshot is immutable")
        if any(
            candidate.status == "APPROVED"
            and candidate.product_id == snapshot.product_id
            and candidate.period == snapshot.period
            for candidate in self._snapshots.values()
        ):
            raise ValueError("approved snapshot already exists for product period")
        approved = replace(snapshot, status="APPROVED", approved_at=datetime.now(UTC))
        self._snapshots[snapshot_id] = approved
        return approved

    def get_snapshot(self, snapshot_id: UUID) -> SnapshotRecord:
        try:
            return self._snapshots[snapshot_id]
        except KeyError as exc:
            raise LookupError("finance snapshot unavailable") from exc

    def get_approved_snapshot(self, product_id: UUID, period: date) -> SnapshotRecord:
        for snapshot in self._snapshots.values():
            if (
                snapshot.product_id == product_id
                and snapshot.period == period
                and snapshot.status == "APPROVED"
            ):
                return snapshot
        raise LookupError("finance snapshot unavailable")

    def register_probe(
        self,
        actor_user_id: UUID,
        product_id: UUID,
        period: date,
        query_fingerprint: str,
    ) -> tuple[int, int]:
        del product_id, period
        now = datetime.now(UTC)
        self._probes.append((actor_user_id, query_fingerprint, now))
        hour_cutoff = now - timedelta(hours=1)
        near_cutoff = now - timedelta(minutes=10)
        hourly = sum(
            actor == actor_user_id and created_at >= hour_cutoff
            for actor, _, created_at in self._probes
        )
        near = sum(
            actor == actor_user_id
            and fingerprint == query_fingerprint
            and created_at >= near_cutoff
            for actor, fingerprint, created_at in self._probes
        )
        return hourly, near

    def raw_ciphertext(self, snapshot_id: UUID) -> bytes:
        return self.get_snapshot(snapshot_id).encrypted.ciphertext

    def probe_count(self, actor_user_id: UUID) -> int:
        return sum(actor == actor_user_id for actor, _, _ in self._probes)

    def list_approved_snapshots(self) -> list[SnapshotRecord]:
        return [snapshot for snapshot in self._snapshots.values() if snapshot.status == "APPROVED"]

    def rotate_envelope_key(self, master_key: bytes) -> int:
        version = max(self._keys, default=0) + 1
        self.add_envelope_key(create_envelope_key(master_key, version=version))
        return version


class PostgresFinanceRepository:
    _SNAPSHOT_COLUMNS = (
        "id, product_id, period, policy_version_id, key_version, nonce, ciphertext, "
        "cost_min, cost_max, currency, contributor_count, actor_user_id, reason, checksum, "
        "status, created_at, approved_at"
    )

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def list_envelope_keys(self) -> dict[int, EnvelopeKey]:
        with psycopg.connect(self._database_url) as db:
            rows = db.execute(
                "SELECT version, wrap_nonce, wrapped_data_key "
                "FROM finance.data_key ORDER BY version"
            ).fetchall()
        return {
            int(version): EnvelopeKey(
                version=int(version),
                wrap_nonce=bytes(wrap_nonce),
                wrapped_data_key=bytes(wrapped_data_key),
            )
            for version, wrap_nonce, wrapped_data_key in rows
        }

    def add_envelope_key(self, key: EnvelopeKey) -> None:
        with psycopg.connect(self._database_url) as db:
            db.execute(
                "INSERT INTO finance.data_key(version, wrap_nonce, wrapped_data_key) "
                "VALUES (%s, %s, %s)",
                (key.version, key.wrap_nonce, key.wrapped_data_key),
            )

    def active_policy(self) -> FinancePolicy:
        with psycopg.connect(self._database_url) as db:
            row = db.execute(
                "SELECT id, contributor_threshold, rounding_step, minimum_fraction, "
                "max_team_queries_per_hour, near_identical_limit "
                "FROM finance.policy_version ORDER BY version_no DESC LIMIT 1"
            ).fetchone()
        if row is None:
            raise RuntimeError("finance policy is not initialized")
        return FinancePolicy(
            id=UUID(str(row[0])),
            contributor_threshold=int(row[1]),
            rounding_step=Decimal(row[2]),
            minimum_fraction=Decimal(str(row[3])),
            max_team_queries_per_hour=int(row[4]),
            near_identical_limit=int(row[5]),
        )

    def insert_snapshot(self, snapshot: SnapshotRecord) -> None:
        with psycopg.connect(self._database_url) as db:
            db.execute(
                "INSERT INTO finance.cost_snapshot "
                "(id, product_id, period, policy_version_id, key_version, nonce, ciphertext, "
                "cost_min, cost_max, currency, contributor_count, actor_user_id, reason, checksum) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    snapshot.id,
                    snapshot.product_id,
                    snapshot.period,
                    snapshot.policy_version_id,
                    snapshot.encrypted.key_version,
                    snapshot.encrypted.nonce,
                    snapshot.encrypted.ciphertext,
                    snapshot.team_summary.cost_min,
                    snapshot.team_summary.cost_max,
                    snapshot.team_summary.currency,
                    snapshot.contributor_count,
                    snapshot.actor_user_id,
                    snapshot.reason,
                    snapshot.checksum,
                ),
            )

    @classmethod
    def _snapshot_from_row(cls, row: tuple[object, ...]) -> SnapshotRecord:
        return SnapshotRecord(
            id=UUID(str(row[0])),
            product_id=UUID(str(row[1])),
            period=row[2] if isinstance(row[2], date) else date.fromisoformat(str(row[2])),
            policy_version_id=UUID(str(row[3])),
            encrypted=EncryptedRecord(
                key_version=int(str(row[4])),
                nonce=_as_bytes(row[5]),
                ciphertext=_as_bytes(row[6]),
            ),
            team_summary=TeamCostSummary(
                product_id=UUID(str(row[1])),
                period=row[2] if isinstance(row[2], date) else date.fromisoformat(str(row[2])),
                cost_min=Decimal(str(row[7])),
                cost_max=Decimal(str(row[8])),
                currency="RUB",
                policy_version=UUID(str(row[3])),
            ),
            contributor_count=int(str(row[10])),
            actor_user_id=UUID(str(row[11])),
            reason=str(row[12]),
            checksum=str(row[13]),
            status=str(row[14]),
            created_at=row[15] if isinstance(row[15], datetime) else None,
            approved_at=row[16] if isinstance(row[16], datetime) else None,
        )

    def approve_snapshot(self, snapshot_id: UUID) -> SnapshotRecord:
        with psycopg.connect(self._database_url) as db:
            row = db.execute(
                f"UPDATE finance.cost_snapshot SET status = 'APPROVED', "  # noqa: S608  # nosec B608
                f"approved_at = clock_timestamp() WHERE id = %s AND status = 'DRAFT' "
                f"RETURNING {self._SNAPSHOT_COLUMNS}",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            raise LookupError("finance snapshot unavailable")
        return self._snapshot_from_row(row)

    def get_snapshot(self, snapshot_id: UUID) -> SnapshotRecord:
        with psycopg.connect(self._database_url) as db:
            row = db.execute(
                f"SELECT {self._SNAPSHOT_COLUMNS} FROM finance.cost_snapshot WHERE id = %s",  # noqa: S608  # nosec B608
                (snapshot_id,),
            ).fetchone()
        if row is None:
            raise LookupError("finance snapshot unavailable")
        return self._snapshot_from_row(row)

    def get_approved_snapshot(self, product_id: UUID, period: date) -> SnapshotRecord:
        with psycopg.connect(self._database_url) as db:
            row = db.execute(
                f"SELECT {self._SNAPSHOT_COLUMNS} FROM finance.cost_snapshot "  # noqa: S608  # nosec B608
                "WHERE product_id = %s AND period = %s AND status = 'APPROVED'",
                (product_id, period),
            ).fetchone()
        if row is None:
            raise LookupError("finance snapshot unavailable")
        return self._snapshot_from_row(row)

    def register_probe(
        self,
        actor_user_id: UUID,
        product_id: UUID,
        period: date,
        query_fingerprint: str,
    ) -> tuple[int, int]:
        with psycopg.connect(self._database_url) as db:
            db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 71))",
                (str(actor_user_id),),
            )
            db.execute(
                "INSERT INTO finance.probe_event"
                "(actor_user_id, product_id, period, query_fingerprint) VALUES (%s, %s, %s, %s)",
                (actor_user_id, product_id, period, query_fingerprint),
            )
            row = db.execute(
                "SELECT count(*) FILTER "
                "(WHERE created_at >= clock_timestamp() - interval '1 hour'), "
                "count(*) FILTER (WHERE query_fingerprint = %s AND "
                "created_at >= clock_timestamp() - interval '10 minutes') "
                "FROM finance.probe_event WHERE actor_user_id = %s",
                (query_fingerprint, actor_user_id),
            ).fetchone()
        if row is None:
            raise RuntimeError("finance probe registration failed")
        return int(row[0]), int(row[1])

    def list_approved_snapshots(self) -> list[SnapshotRecord]:
        with psycopg.connect(self._database_url) as db:
            rows = db.execute(
                f"SELECT {self._SNAPSHOT_COLUMNS} FROM finance.cost_snapshot "  # noqa: S608  # nosec B608
                "WHERE status = 'APPROVED' ORDER BY created_at, id"
            ).fetchall()
        return [self._snapshot_from_row(row) for row in rows]

    def rotate_envelope_key(self, master_key: bytes) -> int:
        with psycopg.connect(self._database_url) as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended('finance-key-rotation', 71))")
            row = db.execute(
                "SELECT COALESCE(max(version), 0) + 1 FROM finance.data_key"
            ).fetchone()
            if row is None:
                raise RuntimeError("finance key rotation failed")
            version = int(str(row[0]))
            key = create_envelope_key(master_key, version=version)
            db.execute(
                "INSERT INTO finance.data_key(version, wrap_nonce, wrapped_data_key) "
                "VALUES (%s, %s, %s)",
                (key.version, key.wrap_nonce, key.wrapped_data_key),
            )
        return version
