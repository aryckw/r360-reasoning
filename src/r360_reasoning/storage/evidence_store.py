"""Where accepted evidence references are kept.

REQ-REA-003: structured mission and event history is persisted; raw RF is not. What is
stored here is a *reference* to an observation plus the structured evidence record --
never IQ, which the canonical contract cannot carry in the first place (REQ-REA-001).

Two implementations behind one port:

* `InMemoryEvidenceStore` -- used by unit tests and by a single-process run;
* `PostgresEvidenceStore` -- the durable one, where the evidence ID is the primary key so
  that idempotency survives a restart and does not depend on a process-local cache.

The port exists because M8 will add real reasoning on top of this, and it should not have
to care which store it is talking to.

R360-DF-WP-002 (fabric-edges.md E5, the-readiness-360) extends the port **additively** with the
source tables: `source_capture`, `source_evidence`, `source_evidence_receipt` and
`source_evidence_rejection`. `store()`, `get()`, `count()` and the `derived_evidence` table are
unchanged (criterion 2.13). Source rows are a different kind of record (immutable source
observations, not derived evidence), so they never share a table with derived evidence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal, Protocol

from google.protobuf import json_format
from r360.evidence.v1 import evidence_pb2

# Storing the serialized message alongside the extracted columns keeps the record exact:
# a later schema change can re-read the original bytes instead of trusting columns that
# were extracted by an older build.
SCHEMA = """
CREATE TABLE IF NOT EXISTS derived_evidence (
    evidence_id      TEXT PRIMARY KEY,
    evidence_type    TEXT        NOT NULL,
    session_id       TEXT,
    sensor_id        TEXT,
    capture_id       TEXT,
    event_time       TIMESTAMPTZ NOT NULL,
    ingest_time      TIMESTAMPTZ NOT NULL,
    logical_time_ns  BIGINT,
    confidence       DOUBLE PRECISION NOT NULL,
    processor_name   TEXT,
    processor_version TEXT,
    payload          BYTEA       NOT NULL,
    stored_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


# Additive source tables (E5). `record_jcs` columns hold the exact canonical bytes and are the
# authority; every other column is extracted from them at insert. `observed_utc` is kept as the
# exact RFC 3339 text (nine fraction digits, as the producer writes it): a TIMESTAMPTZ would
# truncate nanoseconds. Conflicts never overwrite: the stored row is the first accepted copy.
SOURCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_capture (
    capture_id              TEXT PRIMARY KEY,
    session_id              TEXT        NOT NULL,
    record_jcs              BYTEA       NOT NULL,
    capture_sha256          TEXT        NOT NULL,
    attestation             TEXT        NOT NULL,
    artifact_path           TEXT        NOT NULL,
    artifact_sha256         TEXT        NOT NULL,
    counts_total            BIGINT      NOT NULL,
    decoder_revision        TEXT        NOT NULL,
    container_image_digest  TEXT,
    source_input            TEXT        NOT NULL,
    stored_utc              TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS source_evidence (
    source_evidence_id  TEXT PRIMARY KEY,
    capture_id          TEXT        NOT NULL REFERENCES source_capture (capture_id),
    session_id          TEXT        NOT NULL,
    record_index        BIGINT      NOT NULL,
    entity_id           TEXT        NOT NULL,
    observed_utc        TEXT        NOT NULL,
    content_sha256      TEXT        NOT NULL,
    record_jcs          BYTEA       NOT NULL,
    stored_utc          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS source_evidence_receipt (
    ingest_attempt_id   TEXT        NOT NULL,
    source_evidence_id  TEXT        NOT NULL,
    session_id          TEXT        NOT NULL,
    capture_id          TEXT        NOT NULL,
    outcome             TEXT        NOT NULL CHECK (outcome IN ('accepted', 'duplicate')),
    received_utc        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ingest_attempt_id, source_evidence_id)
);
CREATE TABLE IF NOT EXISTS source_evidence_rejection (
    session_id          TEXT   NOT NULL,
    capture_id          TEXT   NOT NULL,
    ingest_attempt_id   TEXT   NOT NULL,
    reason              TEXT   NOT NULL,
    count               BIGINT NOT NULL,
    PRIMARY KEY (session_id, capture_id, ingest_attempt_id, reason)
);
"""

CaptureOutcome = Literal["stored", "duplicate", "conflict"]
EvidenceOutcome = Literal["accepted", "duplicate", "conflict"]


@dataclass(frozen=True)
class SourceCaptureRow:
    """One `source_capture` row (E5); every field but `record_jcs` is extracted from it."""

    capture_id: str
    session_id: str
    record_jcs: bytes
    capture_sha256: str
    attestation: str
    artifact_path: str
    artifact_sha256: str
    counts_total: int
    decoder_revision: str
    container_image_digest: str | None
    source_input: str


@dataclass(frozen=True)
class SourceEvidenceRow:
    """One `source_evidence` row (E5), plus the attempt its receipt belongs to."""

    source_evidence_id: str
    capture_id: str
    session_id: str
    record_index: int
    entity_id: str
    observed_utc: str
    content_sha256: str
    record_jcs: bytes


class EvidenceStore(Protocol):
    """Storage port for accepted evidence."""

    def store(self, evidence: evidence_pb2.DerivedEvidence) -> bool:
        """Store the evidence. Returns False when this ID is already present.

        The return value is what makes the store the durable half of idempotency: the
        caller learns that a delivery was a duplicate even when its in-memory cache has
        long since evicted the ID.
        """

    def get(self, evidence_id: str) -> evidence_pb2.DerivedEvidence | None: ...

    def count(self) -> int: ...

    # -- additive source tables (E5) ------------------------------------------------------------
    def store_source_capture(self, row: SourceCaptureRow) -> CaptureOutcome:
        """Insert a capture record. Identical bytes for a stored `capture_id` -> `duplicate`;
        different bytes -> `conflict`, and the stored row is unchanged."""

    def get_source_capture(self, capture_id: str) -> SourceCaptureRow | None: ...

    def store_source_evidence(
        self, row: SourceEvidenceRow, ingest_attempt_id: str
    ) -> EvidenceOutcome:
        """Insert evidence and its receipt in one transaction. Same ID and same content digest ->
        no new row, a `duplicate` receipt; same ID, different digest -> `conflict`, no receipt,
        stored row unchanged. A repeated receipt for the same attempt is not counted twice."""

    def record_source_rejection(
        self, session_id: str, capture_id: str, ingest_attempt_id: str, reason: str
    ) -> None: ...

    def source_evidence_count(self, capture_id: str) -> int: ...


class InMemoryEvidenceStore:
    """Non-durable store for tests and single-process runs."""

    def __init__(self) -> None:
        self._records: dict[str, bytes] = {}
        self._captures: dict[str, SourceCaptureRow] = {}
        self._source: dict[str, SourceEvidenceRow] = {}
        self._receipts: dict[tuple[str, str], tuple[str, str, str]] = {}
        self._rejections: dict[tuple[str, str, str, str], int] = {}

    def store(self, evidence: evidence_pb2.DerivedEvidence) -> bool:
        if evidence.evidence_id in self._records:
            return False
        self._records[evidence.evidence_id] = evidence.SerializeToString(deterministic=True)
        return True

    def get(self, evidence_id: str) -> evidence_pb2.DerivedEvidence | None:
        payload = self._records.get(evidence_id)
        if payload is None:
            return None
        record = evidence_pb2.DerivedEvidence()
        record.ParseFromString(payload)
        return record

    def count(self) -> int:
        return len(self._records)

    def store_source_capture(self, row: SourceCaptureRow) -> CaptureOutcome:
        stored = self._captures.get(row.capture_id)
        if stored is None:
            self._captures[row.capture_id] = row
            return "stored"
        return "duplicate" if stored.record_jcs == row.record_jcs else "conflict"

    def get_source_capture(self, capture_id: str) -> SourceCaptureRow | None:
        return self._captures.get(capture_id)

    def store_source_evidence(
        self, row: SourceEvidenceRow, ingest_attempt_id: str
    ) -> EvidenceOutcome:
        stored = self._source.get(row.source_evidence_id)
        outcome: EvidenceOutcome
        if stored is None:
            self._source[row.source_evidence_id] = row
            outcome = "accepted"
        elif stored.content_sha256 == row.content_sha256:
            outcome = "duplicate"
        else:
            return "conflict"
        key = (ingest_attempt_id, row.source_evidence_id)
        self._receipts.setdefault(key, (row.session_id, row.capture_id, outcome))
        return outcome

    def record_source_rejection(
        self, session_id: str, capture_id: str, ingest_attempt_id: str, reason: str
    ) -> None:
        key = (session_id, capture_id, ingest_attempt_id, reason)
        self._rejections[key] = self._rejections.get(key, 0) + 1

    def source_evidence_count(self, capture_id: str) -> int:
        return sum(1 for r in self._source.values() if r.capture_id == capture_id)

    def receipts(self, ingest_attempt_id: str) -> dict[str, str]:
        """Test view: source_evidence_id -> receipt outcome for one attempt."""
        return {k[1]: v[2] for k, v in self._receipts.items() if k[0] == ingest_attempt_id}

    def rejections(self) -> dict[tuple[str, str, str, str], int]:
        """Test view of `source_evidence_rejection`."""
        return dict(self._rejections)


class PostgresEvidenceStore:
    """Durable store. The evidence ID is the primary key, which is the point.

    Idempotency is enforced by the database rather than by application logic: an insert of
    an ID that is already present is a no-op, whatever the application believed about its
    cache, and whatever order two workers happened to run in.
    """

    def __init__(self, connection: object) -> None:
        # Typed as object so this module does not import psycopg at definition time; the
        # caller supplies a live connection.
        self._connection = connection

    def initialize(self) -> None:
        with self._connection.cursor() as cursor:  # type: ignore[attr-defined]
            cursor.execute(SCHEMA)
            cursor.execute(SOURCE_SCHEMA)
        self._connection.commit()  # type: ignore[attr-defined]

    def store(self, evidence: evidence_pb2.DerivedEvidence) -> bool:
        time = evidence.observation.time
        with self._connection.cursor() as cursor:  # type: ignore[attr-defined]
            cursor.execute(
                """
                INSERT INTO derived_evidence (
                    evidence_id, evidence_type, session_id, sensor_id, capture_id,
                    event_time, ingest_time, logical_time_ns, confidence,
                    processor_name, processor_version, payload
                )
                VALUES (%s, %s, %s, %s, %s, to_timestamp(%s), to_timestamp(%s), %s, %s, %s, %s, %s)
                ON CONFLICT (evidence_id) DO NOTHING
                """,
                (
                    evidence.evidence_id,
                    evidence_pb2.EvidenceType.Name(evidence.evidence_type),
                    evidence.observation.session_id,
                    evidence.observation.sensor_id,
                    evidence.observation.capture_id,
                    time.event_time.seconds + time.event_time.nanos / 1e9,
                    time.ingest_time.seconds + time.ingest_time.nanos / 1e9,
                    time.logical_time_ns if time.HasField("logical_time_ns") else None,
                    evidence.confidence,
                    evidence.provenance.processor_name,
                    evidence.provenance.processor_version,
                    evidence.SerializeToString(deterministic=True),
                ),
            )
            inserted: bool = cursor.rowcount == 1
        self._connection.commit()  # type: ignore[attr-defined]
        return inserted

    def get(self, evidence_id: str) -> evidence_pb2.DerivedEvidence | None:
        with self._connection.cursor() as cursor:  # type: ignore[attr-defined]
            cursor.execute(
                "SELECT payload FROM derived_evidence WHERE evidence_id = %s", (evidence_id,)
            )
            row = cursor.fetchone()
        if row is None:
            return None
        record = evidence_pb2.DerivedEvidence()
        record.ParseFromString(bytes(row[0]))
        return record

    def count(self) -> int:
        with self._connection.cursor() as cursor:  # type: ignore[attr-defined]
            cursor.execute("SELECT count(*) FROM derived_evidence")
            row = cursor.fetchone()
        return int(row[0]) if row else 0

    # -- additive source tables (E5) ------------------------------------------------------------
    def store_source_capture(self, row: SourceCaptureRow) -> CaptureOutcome:
        connection = self._connection
        try:
            with connection.cursor() as cursor:  # type: ignore[attr-defined]
                cursor.execute(
                    """
                    INSERT INTO source_capture (
                        capture_id, session_id, record_jcs, capture_sha256, attestation,
                        artifact_path, artifact_sha256, counts_total, decoder_revision,
                        container_image_digest, source_input
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (capture_id) DO NOTHING
                    """,
                    (
                        row.capture_id,
                        row.session_id,
                        row.record_jcs,
                        row.capture_sha256,
                        row.attestation,
                        row.artifact_path,
                        row.artifact_sha256,
                        row.counts_total,
                        row.decoder_revision,
                        row.container_image_digest,
                        row.source_input,
                    ),
                )
                inserted = cursor.rowcount == 1
                if not inserted:
                    cursor.execute(
                        "SELECT record_jcs FROM source_capture WHERE capture_id = %s",
                        (row.capture_id,),
                    )
                    existing = cursor.fetchone()
            connection.commit()  # type: ignore[attr-defined]
        except Exception:
            connection.rollback()  # type: ignore[attr-defined]
            raise
        if inserted:
            return "stored"
        return "duplicate" if existing and bytes(existing[0]) == row.record_jcs else "conflict"

    def get_source_capture(self, capture_id: str) -> SourceCaptureRow | None:
        with self._connection.cursor() as cursor:  # type: ignore[attr-defined]
            cursor.execute(
                """
                SELECT capture_id, session_id, record_jcs, capture_sha256, attestation,
                       artifact_path, artifact_sha256, counts_total, decoder_revision,
                       container_image_digest, source_input
                FROM source_capture WHERE capture_id = %s
                """,
                (capture_id,),
            )
            r = cursor.fetchone()
        self._connection.commit()  # type: ignore[attr-defined]
        if r is None:
            return None
        return SourceCaptureRow(
            r[0], r[1], bytes(r[2]), r[3], r[4], r[5], r[6], int(r[7]), r[8], r[9], r[10]
        )

    def store_source_evidence(
        self, row: SourceEvidenceRow, ingest_attempt_id: str
    ) -> EvidenceOutcome:
        connection = self._connection
        outcome: EvidenceOutcome
        try:
            with connection.cursor() as cursor:  # type: ignore[attr-defined]
                cursor.execute(
                    """
                    INSERT INTO source_evidence (
                        source_evidence_id, capture_id, session_id, record_index, entity_id,
                        observed_utc, content_sha256, record_jcs
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_evidence_id) DO NOTHING
                    """,
                    (
                        row.source_evidence_id,
                        row.capture_id,
                        row.session_id,
                        row.record_index,
                        row.entity_id,
                        row.observed_utc,
                        row.content_sha256,
                        row.record_jcs,
                    ),
                )
                if cursor.rowcount == 1:
                    outcome = "accepted"
                else:
                    cursor.execute(
                        "SELECT content_sha256 FROM source_evidence"
                        " WHERE source_evidence_id = %s FOR SHARE",
                        (row.source_evidence_id,),
                    )
                    existing = cursor.fetchone()
                    if existing is None or existing[0] != row.content_sha256:
                        connection.rollback()  # type: ignore[attr-defined]
                        return "conflict"
                    outcome = "duplicate"
                cursor.execute(
                    """
                    INSERT INTO source_evidence_receipt (
                        ingest_attempt_id, source_evidence_id, session_id, capture_id, outcome
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (ingest_attempt_id, source_evidence_id) DO NOTHING
                    """,
                    (
                        ingest_attempt_id,
                        row.source_evidence_id,
                        row.session_id,
                        row.capture_id,
                        outcome,
                    ),
                )
            connection.commit()  # type: ignore[attr-defined]  # row and receipt: one transaction
        except Exception:
            connection.rollback()  # type: ignore[attr-defined]
            raise
        return outcome

    def record_source_rejection(
        self, session_id: str, capture_id: str, ingest_attempt_id: str, reason: str
    ) -> None:
        connection = self._connection
        try:
            with connection.cursor() as cursor:  # type: ignore[attr-defined]
                cursor.execute(
                    """
                    INSERT INTO source_evidence_rejection (
                        session_id, capture_id, ingest_attempt_id, reason, count
                    )
                    VALUES (%s, %s, %s, %s, 1)
                    ON CONFLICT (session_id, capture_id, ingest_attempt_id, reason)
                    DO UPDATE SET count = source_evidence_rejection.count + 1
                    """,
                    (session_id, capture_id, ingest_attempt_id, reason),
                )
            connection.commit()  # type: ignore[attr-defined]
        except Exception:
            connection.rollback()  # type: ignore[attr-defined]
            raise

    def source_evidence_count(self, capture_id: str) -> int:
        with self._connection.cursor() as cursor:  # type: ignore[attr-defined]
            cursor.execute(
                "SELECT count(*) FROM source_evidence WHERE capture_id = %s", (capture_id,)
            )
            row = cursor.fetchone()
        self._connection.commit()  # type: ignore[attr-defined]
        return int(row[0]) if row else 0


def evidence_to_json(evidence: evidence_pb2.DerivedEvidence) -> str:
    """Readable form for diagnostics and fixtures. Never the storage format."""
    return json.dumps(
        json_format.MessageToDict(evidence, preserving_proto_field_name=True),
        indent=2,
        sort_keys=True,
    )
