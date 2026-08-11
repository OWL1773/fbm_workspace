from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from uuid import UUID

import psycopg
import pytest
from apps.audit.verify import AuditChainRow, verify_rows
from psycopg import errors

pytestmark = pytest.mark.integration


def _required_url(name: str) -> str:
    value = os.environ.get(name)
    if value is None:
        pytest.skip(f"{name} is required for database privilege tests")
    return value


def _first_value(cursor: psycopg.Cursor[tuple[object, ...]]) -> object:
    row = cursor.fetchone()
    assert row is not None
    return row[0]


def test_workspace_role_cannot_read_finance_raw_table() -> None:
    with psycopg.connect(_required_url("FBM_TEST_WORKSPACE_DATABASE_URL"), autocommit=True) as db:
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("SELECT encrypted_payload FROM finance.sensitive_rate")


def test_finance_role_cannot_read_workspace_business_table() -> None:
    with psycopg.connect(_required_url("FBM_TEST_FINANCE_DATABASE_URL"), autocommit=True) as db:
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("SELECT marker FROM workspace.health_probe")


def test_workspace_role_can_read_workspace_schema() -> None:
    with psycopg.connect(_required_url("FBM_TEST_WORKSPACE_DATABASE_URL"), autocommit=True) as db:
        marker = db.execute("SELECT marker FROM workspace.health_probe").fetchone()

    assert marker == ("ready",)


def test_backup_role_can_read_all_backup_schemas_but_cannot_write() -> None:
    with psycopg.connect(_required_url("FBM_TEST_BACKUP_DATABASE_URL"), autocommit=True) as db:
        assert _first_value(db.execute("SELECT count(*) FROM workspace.health_probe")) is not None
        assert _first_value(db.execute("SELECT count(*) FROM finance.sensitive_rate")) is not None
        assert _first_value(db.execute("SELECT count(*) FROM audit.event")) is not None
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("UPDATE workspace.health_probe SET marker = 'forbidden'")
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("DELETE FROM audit.event")


def test_workspace_role_can_use_every_workspace_sequence() -> None:
    with psycopg.connect(_required_url("FBM_TEST_ADMIN_DATABASE_URL"), autocommit=True) as db:
        sequences = db.execute(
            "SELECT c.relname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'S' AND n.nspname = 'workspace' ORDER BY c.relname"
        ).fetchall()
        assert sequences, "Django migrations must create at least one workspace sequence"
        missing = [
            name
            for (name,) in sequences
            if not _first_value(
                db.execute(
                    "SELECT has_sequence_privilege('fbm_workspace', %s, 'USAGE')",
                    (f"workspace.{name}",),
                )
            )
        ]

    assert missing == []


def test_audit_writer_can_append_but_cannot_mutate_events() -> None:
    with psycopg.connect(_required_url("FBM_TEST_AUDIT_DATABASE_URL"), autocommit=True) as db:
        event_id = _first_value(
            db.execute(
                "SELECT audit.append_event(%s::jsonb)",
                ('{"action":"integration.append","status":"SUCCESS"}',),
            )
        )

        assert isinstance(event_id, UUID)
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("UPDATE audit.event SET payload = '{}'::jsonb WHERE id = %s", (event_id,))
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("DELETE FROM audit.event WHERE id = %s", (event_id,))


def test_audit_reader_is_read_only() -> None:
    with psycopg.connect(
        _required_url("FBM_TEST_AUDIT_READER_DATABASE_URL"), autocommit=True
    ) as db:
        assert _first_value(db.execute("SELECT count(*) FROM audit.event")) is not None
        with pytest.raises(errors.InsufficientPrivilege):
            db.execute("UPDATE audit.event SET payload = '{}'::jsonb")


def test_audit_events_form_a_hash_chain() -> None:
    admin_url = _required_url("FBM_TEST_ADMIN_DATABASE_URL")
    audit_url = _required_url("FBM_TEST_AUDIT_DATABASE_URL")
    with psycopg.connect(audit_url, autocommit=True) as writer:
        first = _first_value(
            writer.execute(
                "SELECT audit.append_event(%s::jsonb)",
                ('{"action":"chain.first","status":"SUCCESS"}',),
            )
        )
        second = _first_value(
            writer.execute(
                "SELECT audit.append_event(%s::jsonb)",
                ('{"action":"chain.second","status":"SUCCESS"}',),
            )
        )

    with psycopg.connect(admin_url, autocommit=True) as admin:
        rows = admin.execute(
            "SELECT id, previous_event_hash, event_hash FROM audit.event WHERE id IN (%s, %s) "
            "ORDER BY sequence_no",
            (first, second),
        ).fetchall()

    assert rows[1][1] == rows[0][2]
    assert len(rows[0][2]) == 64
    assert len(rows[1][2]) == 64


def test_concurrent_audit_appends_remain_one_linear_chain() -> None:
    audit_url = _required_url("FBM_TEST_AUDIT_DATABASE_URL")
    admin_url = _required_url("FBM_TEST_ADMIN_DATABASE_URL")

    def append(index: int) -> object:
        with psycopg.connect(audit_url, autocommit=True) as writer:
            return _first_value(
                writer.execute(
                    "SELECT audit.append_event(%s::jsonb)",
                    (f'{{"action":"concurrent.{index}","status":"SUCCESS"}}',),
                )
            )

    with ThreadPoolExecutor(max_workers=8) as executor:
        event_ids = list(executor.map(append, range(16)))
    with psycopg.connect(admin_url, autocommit=True) as admin:
        rows = admin.execute(
            "SELECT id, previous_event_hash, event_hash FROM audit.event WHERE id = ANY(%s) "
            "ORDER BY sequence_no",
            (event_ids,),
        ).fetchall()

    assert len(rows) == 16
    assert len({row[0] for row in rows}) == 16
    for previous, current in pairwise(rows):
        assert current[1] == previous[2]


def test_python_verifier_accepts_database_chain() -> None:
    reader_url = _required_url("FBM_TEST_AUDIT_READER_DATABASE_URL")
    with psycopg.connect(reader_url, autocommit=True) as reader:
        rows = [
            AuditChainRow(*row)
            for row in reader.execute(
                "SELECT sequence_no, id, timestamp, payload::text, previous_event_hash, event_hash "
                "FROM audit.event ORDER BY sequence_no"
            ).fetchall()
        ]

    result = verify_rows(rows)
    assert result.valid is True
    assert result.checked_events == len(rows)
