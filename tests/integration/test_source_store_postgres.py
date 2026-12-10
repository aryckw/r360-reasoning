"""R360-DF-WP-002 E5 source tables against a real PostgreSQL.

REQ-REA-012, REQ-REA-013, REQ-REA-014.

Each test uses fresh identifiers, so rows from earlier runs in the same database never interfere.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from r360_reasoning.intake.consumer import EvidenceIntake
from r360_reasoning.intake.source_intake import CaptureIntake, SourceEvidenceIntake
from r360_reasoning.storage.evidence_store import PostgresEvidenceStore
from source_fixtures import (
    capture_payload,
    capture_record,
    capture_topic,
    evidence_message,
    evidence_topic,
    record_jcs,
)

POSTGRES_DSN = os.environ.get(
    "R360_POSTGRES_DSN", "postgresql://r360:r360-dev-only@postgres:5432/r360"
)


@pytest.fixture
def store() -> Iterator[PostgresEvidenceStore]:
    connection = psycopg.connect(POSTGRES_DSN)
    store = PostgresEvidenceStore(connection)
    store.initialize()
    yield store
    connection.close()


def query(sql: str, *args: object) -> list[tuple[object, ...]]:
    with psycopg.connect(POSTGRES_DSN) as connection, connection.cursor() as cursor:
        cursor.execute(sql, args)
        return list(cursor.fetchall())


def fresh() -> tuple[dict[str, object], str]:
    tag = uuid.uuid4().hex[:10]
    return capture_record(f"cap-pg-{tag}", f"sess-pg-{tag}"), tag


def test_four_additive_tables_exist_beside_derived_evidence(store: PostgresEvidenceStore) -> None:
    """REQ-REA-014, criterion 2.12: the E5 tables, keyed as written; derived_evidence unchanged."""
    keys = dict(
        query(
            """
            SELECT tc.table_name, string_agg(kcu.column_name, ',' ORDER BY kcu.ordinal_position)
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name AND tc.table_name = kcu.table_name
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_name IN ('source_capture', 'source_evidence', 'source_evidence_receipt',
                                    'source_evidence_rejection', 'derived_evidence')
            GROUP BY tc.table_name
            """
        )
    )
    assert keys == {
        "source_capture": "capture_id",
        "source_evidence": "source_evidence_id",
        "source_evidence_receipt": "ingest_attempt_id,source_evidence_id",
        "source_evidence_rejection": "session_id,capture_id,ingest_attempt_id,reason",
        "derived_evidence": "evidence_id",
    }


def test_capture_round_trips_byte_for_byte_and_conflict_never_overwrites(
    store: PostgresEvidenceStore,
) -> None:
    """REQ-REA-012, criterion 2.12: exact JCS bytes stored; a different record is refused."""
    record, tag = fresh()
    intake = CaptureIntake(store)
    topic = capture_topic(f"sess-pg-{tag}")
    assert intake.handle_payload(capture_payload(record), topic).accepted
    assert intake.handle_payload(capture_payload(record), topic).duplicate
    changed = dict(record, last_arrival_utc="2026-12-10T13:01:42.000000Z")
    assert intake.handle_payload(capture_payload(changed), topic).rejected_reason == (
        "CAPTURE_RECORD_CONFLICT"
    )
    rows = query(
        "SELECT record_jcs, capture_sha256, counts_total FROM source_capture WHERE capture_id = %s",
        record["capture_id"],
    )
    assert len(rows) == 1
    assert bytes(rows[0][0]) == record_jcs(record)  # type: ignore[arg-type]
    assert rows[0][2] == 11


def test_evidence_row_and_receipts_across_two_attempts(store: PostgresEvidenceStore) -> None:
    """REQ-REA-014, criterion 2.9: one row; accepted, then duplicate receipts; no double count."""
    record, tag = fresh()
    session = f"sess-pg-{tag}"
    CaptureIntake(store).handle_payload(capture_payload(record), capture_topic(session))
    intake = SourceEvidenceIntake(store)
    first = evidence_message(record, attempt=f"ing-{tag}-1").SerializeToString()
    second = evidence_message(record, attempt=f"ing-{tag}-2").SerializeToString()
    assert intake.handle_payload(first, evidence_topic(session)).accepted
    assert intake.handle_payload(first, evidence_topic(session)).duplicate  # QoS 1 redelivery
    assert intake.handle_payload(second, evidence_topic(session)).duplicate
    assert store.source_evidence_count(str(record["capture_id"])) == 1
    receipts = query(
        "SELECT ingest_attempt_id, outcome FROM source_evidence_receipt WHERE capture_id = %s"
        " ORDER BY ingest_attempt_id",
        record["capture_id"],
    )
    assert receipts == [(f"ing-{tag}-1", "accepted"), (f"ing-{tag}-2", "duplicate")]


def test_conflict_commits_neither_row_nor_receipt_and_is_counted(
    store: PostgresEvidenceStore,
) -> None:
    """REQ-REA-013, REQ-REA-014: a conflicting copy leaves the row and receipts unchanged."""
    record, tag = fresh()
    session = f"sess-pg-{tag}"
    CaptureIntake(store).handle_payload(capture_payload(record), capture_topic(session))
    intake = SourceEvidenceIntake(store)
    intake.handle_payload(
        evidence_message(record, attempt=f"ing-{tag}-1").SerializeToString(),
        evidence_topic(session),
    )
    conflicting = evidence_message(record, attempt=f"ing-{tag}-2", entity_id="9:9:9")
    for _ in range(2):
        result = intake.handle_payload(conflicting.SerializeToString(), evidence_topic(session))
        assert result.rejected_reason == "SOURCE_EVIDENCE_CONFLICT"
    assert query(
        "SELECT entity_id FROM source_evidence WHERE capture_id = %s", record["capture_id"]
    ) == [("1:2:3",)]
    assert query(
        "SELECT count(*) FROM source_evidence_receipt WHERE ingest_attempt_id = %s",
        f"ing-{tag}-2",
    ) == [(0,)]
    assert query(
        "SELECT reason, count FROM source_evidence_rejection WHERE ingest_attempt_id = %s",
        f"ing-{tag}-2",
    ) == [("SOURCE_EVIDENCE_CONFLICT", 2)]


def test_unknown_capture_is_attributed_and_not_stored(store: PostgresEvidenceStore) -> None:
    """REQ-REA-013: an early record is UNKNOWN_CAPTURE; no hold buffer, no row."""
    record, tag = fresh()
    session = f"sess-pg-{tag}"
    result = SourceEvidenceIntake(store).handle_payload(
        evidence_message(record, attempt=f"ing-{tag}").SerializeToString(), evidence_topic(session)
    )
    assert result.rejected_reason == "UNKNOWN_CAPTURE"
    assert query(
        "SELECT session_id, capture_id, reason, count FROM source_evidence_rejection"
        " WHERE ingest_attempt_id = %s",
        f"ing-{tag}",
    ) == [(session, record["capture_id"], "UNKNOWN_CAPTURE", 1)]


def test_store_is_unchanged_for_derived_evidence(store: PostgresEvidenceStore) -> None:
    """REQ-REA-014, criterion 2.13: store() still inserts once by evidence ID."""
    from test_idempotent_intake import make_evidence

    evidence_id = f"ev-pg-{uuid.uuid4().hex[:10]}"
    intake = EvidenceIntake(store)
    payload = make_evidence(evidence_id).SerializeToString()
    assert intake.handle_payload(payload).accepted
    assert intake.handle_payload(payload).duplicate
    assert query("SELECT count(*) FROM derived_evidence WHERE evidence_id = %s", evidence_id) == [
        (1,)
    ]
