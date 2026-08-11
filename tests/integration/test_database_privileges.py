from __future__ import annotations

import os
from uuid import UUID

import psycopg
import pytest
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
