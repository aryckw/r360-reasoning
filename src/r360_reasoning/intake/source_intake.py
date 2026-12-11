"""Source capture and source evidence intake (R360-DF-WP-002; fabric-edges.md E4 and E5).

Two additive intakes beside `EvidenceIntake`, one message type per topic (ADR-0007):

    r360/v1/{session_id}/source/capture   r360.source.v1.CaptureRecord   -> CaptureIntake
    r360/v1/{session_id}/source/evidence  r360.source.v1.SourceEvidence  -> SourceEvidenceIntake

They follow `EvidenceIntake`'s shape (validate, decide durably in the store, count every outcome)
and reuse `IntakeResult` and `IntakeMetrics`. Validation order is the E4 contract's, first
failure wins:

    INVALID_PAYLOAD -> SESSION_MISMATCH -> UNKNOWN_CAPTURE -> CAPTURE_DIGEST_MISMATCH
    -> SOURCE_EVIDENCE_CONFLICT (evidence)        CAPTURE_RECORD_CONFLICT (capture)

Attribution (F32, criterion 2.8): every refusal is also counted in `source_evidence_rejection`, so
E4-COMPLETION reports it by reason. An evidence payload that parses is attributed to its own
(session_id, capture_id, ingest_attempt_id). A capture refusal is attributed to the payload's
(session_id, capture_id) with ingest_attempt_id '' (a capture record carries no attempt).
A payload that does not parse is attributed to the topic's session only:
(topic session, '', '', INVALID_PAYLOAD).
No hold buffer: an early record is `UNKNOWN_CAPTURE`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

import rfc8785
from jsonschema import Draft202012Validator, FormatChecker
from r360.source.v1 import source_pb2

from r360_reasoning.intake.idempotency import IntakeMetrics, IntakeResult
from r360_reasoning.storage.evidence_store import EvidenceStore, SourceCaptureRow, SourceEvidenceRow

LOGGER = logging.getLogger(__name__)

CAPTURE_SUBSCRIPTION = "r360/v1/+/source/capture"
EVIDENCE_SUBSCRIPTION = "r360/v1/+/source/evidence"
SCHEMA_DIR = Path(__file__).resolve().parents[3] / "contracts" / "additive" / "schemas"
NORMALIZATION_DROPPED = ("ingest_attempt_id", "replay_attempt_id", "delivery")

_ENUMS: dict[str, tuple[str, Any]] = {
    "pdu_type": ("PDU_TYPE_", source_pb2.PduType),
    "time_encoding": ("TIME_ENCODING_", source_pb2.TimeEncoding),
    "attestation": ("ATTESTATION_", source_pb2.Attestation),
    "event_time_basis": ("EVENT_TIME_BASIS_", source_pb2.EventTimeBasis),
}
_OPTIONAL = ("replay_attempt_id", "tick", "observed_dt_s", "arrival_offset_ns")
_PLAIN = (
    "source_evidence_id",
    "capture_id",
    "ingest_attempt_id",
    "session_id",
    "record_index",
    "entity_id",
    "observed_utc",
    "provenance_sha256",
    "manifest_sha256",
    "datagram_sha256",
    "observation_reference",
)


class _Invalid(ValueError):
    pass


# RFC 3339 date-time (jsonschema skips "format" unless a checker is given, and its own date-time
# checker needs an optional package): full date, time, optional fraction, Z or a numeric offset
# whose hour is 00-23 and minute 00-59 (RFC 3339 time-numoffset).
_RFC3339 = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)$"
)


# E4: a session ID is exactly one MQTT topic level (whole string; no whitespace, /, +, #, NUL).
_SESSION = re.compile(r"[^\s/+#\x00]+")


def _is_date_time(value: object) -> bool:
    if not isinstance(value, str):
        return True
    if not _RFC3339.match(value):
        return False
    try:
        datetime.fromisoformat(value.upper().replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


_FORMATS = FormatChecker(formats=())
_FORMATS.checkers["date-time"] = (_is_date_time, ())


@cache
def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=_FORMATS)


def _schema_valid(name: str, document: Any) -> bool:
    return not any(True for _ in _validator(name).iter_errors(document))


def jcs(document: Any) -> bytes:
    """RFC 8785 canonical bytes (fabric-edges.md, Common rules)."""
    data: bytes = rfc8785.dumps(document)
    return data


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _Invalid(f"duplicate key {key!r}")
        out[key] = value
    return out


def _no_constant(token: str) -> Any:
    raise _Invalid(f"non-JSON constant {token}")


def topic_session(topic: str) -> str | None:
    """`{session_id}` of `r360/v1/{session_id}/source/{capture|evidence}`, or None."""
    parts = topic.split("/")
    if len(parts) != 5 or parts[:2] != ["r360", "v1"] or parts[3] != "source" or not parts[2]:
        return None
    return parts[2]


def content_sha256(document: dict[str, Any]) -> str:
    """Normalization (Common rules): drop ingest_attempt_id, replay_attempt_id, delivery and
    dual_time.ingest_utc, then SHA-256 over the JCS bytes."""
    normalized = {k: v for k, v in document.items() if k not in NORMALIZATION_DROPPED}
    normalized["dual_time"] = {k: v for k, v in document["dual_time"].items() if k != "ingest_utc"}
    return hashlib.sha256(jcs(normalized)).hexdigest()


def source_input(record: dict[str, Any]) -> str:
    """`source_input` as the catalog item shows it (E5): `dis_udp_endpoint HOST:PORT` (the multicast
    group when set) or `native_recording_file PATH`."""
    given = record["input"]
    if given["kind"] == "dis_udp_endpoint":
        host = given["multicast_group"] or given["address"]
        return f"dis_udp_endpoint {host}:{given['port']}"
    return f"native_recording_file {given['path']}"


def evidence_document(message: source_pb2.SourceEvidence) -> dict[str, Any]:
    """`source-evidence-v1` JSON from the wire message (mapping rules in `source.proto`'s header).
    Raises `_Invalid` for an `*_UNSPECIFIED` or unknown enum number (proto3 keeps unknown
    numbers)."""
    doc: dict[str, Any] = {key: getattr(message, key) for key in _PLAIN}
    for key in _OPTIONAL:
        doc[key] = getattr(message, key) if message.HasField(key) else None
    for key, (prefix, enum) in _ENUMS.items():
        number = getattr(message, key)
        if number == 0:
            raise _Invalid(f"{key} is unspecified")
        if number not in enum.values():
            raise _Invalid(f"{key} {number} is not a known value")
        name = enum.Name(number)[len(prefix) :].lower()
        doc[key] = name.replace("_", "-") if key == "time_encoding" else name
    mode = message.delivery.mode
    if mode not in (source_pb2.DELIVERY_MODE_TX, source_pb2.DELIVERY_MODE_RX):
        raise _Invalid(f"delivery.mode {mode} is unspecified or unknown")
    doc["tx_extent"] = {
        "byte_offset": message.tx_extent.byte_offset,
        "byte_length": message.tx_extent.byte_length,
    }
    doc["dual_time"] = {
        "event_utc": message.dual_time.event_utc,
        "ingest_utc": message.dual_time.ingest_utc,
    }
    doc["delivery"] = {
        "mode": "tx" if mode == source_pb2.DELIVERY_MODE_TX else "rx",
        "rx_sequence": message.delivery.rx_sequence,
    }
    return doc


def capture_row(record_jcs: bytes, capture_id: str, session_id: str) -> SourceCaptureRow:
    """The `source_capture` row for a capture record payload; raises `_Invalid` (INVALID_PAYLOAD)
    unless `record_jcs` is canonical JSON of a valid capture record for the message's IDs."""
    try:
        record = json.loads(
            record_jcs.decode("utf-8"),
            object_pairs_hook=_reject_duplicates,
            parse_constant=_no_constant,
        )
    except (UnicodeDecodeError, ValueError) as error:
        raise _Invalid(f"record_jcs is not JSON: {error}") from error
    if not isinstance(record, dict) or not _schema_valid("capture-record-v1", record):
        raise _Invalid("record_jcs is not a valid capture-record-v1")
    try:
        canonical = jcs(record)
    except rfc8785.CanonicalizationError as error:  # e.g. an integer beyond 2**53 - 1 (I-JSON)
        raise _Invalid(f"record_jcs is outside the RFC 8785 domain: {error!r}") from error
    if canonical != record_jcs:
        raise _Invalid("record_jcs is not in RFC 8785 canonical form")
    if record["capture_id"] != capture_id or record["session_id"] != session_id:
        raise _Invalid("record_jcs names another capture or session than the message")
    return SourceCaptureRow(
        capture_id=capture_id,
        session_id=session_id,
        record_jcs=record_jcs,
        capture_sha256=hashlib.sha256(record_jcs).hexdigest(),
        attestation=record["attestation"],
        artifact_path=record["artifact"]["path"],
        artifact_sha256=record["artifact"]["sha256"],
        counts_total=record["counts"]["total"],
        decoder_revision=record["receiver"]["decoder_revision"],
        container_image_digest=record["receiver"]["container_image_digest"],
        source_input=source_input(record),
    )


class _SourceIntakeBase:
    def __init__(self, store: EvidenceStore) -> None:
        self._store = store
        self.metrics = IntakeMetrics()

    def _unparseable(self, topic: str) -> IntakeResult:
        self._unattributed(topic, "INVALID_PAYLOAD")
        return self._count_reject("", "INVALID_PAYLOAD")

    def _unattributed(self, topic: str, reason: str) -> None:
        session = topic_session(topic)
        if session is not None:
            self._store.record_source_rejection(session, "", "", reason)

    def _count_reject(self, item_id: str, reason: str) -> IntakeResult:
        self.metrics.rejected_total += 1
        self.metrics.rejected_by_reason[reason] = self.metrics.rejected_by_reason.get(reason, 0) + 1
        LOGGER.warning("rejected source payload %s: %s", item_id or "<no id>", reason)
        return IntakeResult(accepted=False, evidence_id=item_id, rejected_reason=reason)

    def _duplicate(self, item_id: str) -> IntakeResult:
        self.metrics.duplicate_total += 1
        return IntakeResult(accepted=False, evidence_id=item_id, duplicate=True)

    def _accepted(self, item_id: str) -> IntakeResult:
        self.metrics.accepted_total += 1
        return IntakeResult(accepted=True, evidence_id=item_id)


class CaptureIntake(_SourceIntakeBase):
    """`r360/v1/{session_id}/source/capture`: store the capture record's exact bytes, once."""

    def handle_payload(self, payload: bytes, topic: str) -> IntakeResult:
        self.metrics.received_total += 1
        message = source_pb2.CaptureRecord()
        try:
            message.ParseFromString(payload)
        except Exception:  # noqa: BLE001 - any parse failure is the same decision
            return self._unparseable(topic)

        def reject(reason: str) -> IntakeResult:
            if _SESSION.fullmatch(message.session_id) and message.capture_id:
                self._store.record_source_rejection(
                    message.session_id, message.capture_id, "", reason
                )
            else:
                self._unattributed(topic, reason)
            return self._count_reject(message.capture_id, reason)

        try:
            row = capture_row(message.record_jcs, message.capture_id, message.session_id)
        except _Invalid:
            return reject("INVALID_PAYLOAD")
        if topic_session(topic) != message.session_id:
            return reject("SESSION_MISMATCH")
        outcome = self._store.store_source_capture(row)
        if outcome == "conflict":
            return reject("CAPTURE_RECORD_CONFLICT")
        if outcome == "duplicate":
            return self._duplicate(message.capture_id)
        return self._accepted(message.capture_id)


class SourceEvidenceIntake(_SourceIntakeBase):
    """`r360/v1/{session_id}/source/evidence`: evidence row and receipt in one transaction."""

    def handle_payload(self, payload: bytes, topic: str) -> IntakeResult:
        self.metrics.received_total += 1
        message = source_pb2.SourceEvidence()
        try:
            message.ParseFromString(payload)
        except Exception:  # noqa: BLE001 - unparseable: attributable to the topic session only
            return self._unparseable(topic)
        evidence_id = message.source_evidence_id

        def reject(reason: str) -> IntakeResult:
            ids = (message.capture_id, message.ingest_attempt_id)
            if _SESSION.fullmatch(message.session_id) and all(ids):
                self._store.record_source_rejection(message.session_id, *ids, reason)
            else:
                self._unattributed(topic, reason)
            return self._count_reject(evidence_id, reason)

        try:
            document = evidence_document(message)
        except _Invalid:
            return reject("INVALID_PAYLOAD")
        if not _schema_valid("source-evidence-v1", document):
            return reject("INVALID_PAYLOAD")
        try:  # both canonical forms now, so a value outside the RFC 8785 domain is INVALID_PAYLOAD
            record_jcs, content = jcs(document), content_sha256(document)
        except rfc8785.CanonicalizationError:  # e.g. delivery.rx_sequence beyond 2**53 - 1
            return reject("INVALID_PAYLOAD")
        if topic_session(topic) != message.session_id:
            return reject("SESSION_MISMATCH")
        capture = self._store.get_source_capture(message.capture_id)
        if capture is None or capture.session_id != message.session_id:
            return reject("UNKNOWN_CAPTURE")
        if message.manifest_sha256 != capture.capture_sha256:
            return reject("CAPTURE_DIGEST_MISMATCH")
        row = SourceEvidenceRow(
            source_evidence_id=evidence_id,
            capture_id=message.capture_id,
            session_id=message.session_id,
            record_index=message.record_index,
            entity_id=message.entity_id,
            observed_utc=message.observed_utc,
            content_sha256=content,
            record_jcs=record_jcs,
        )
        outcome = self._store.store_source_evidence(row, message.ingest_attempt_id)
        if outcome == "conflict":
            return reject("SOURCE_EVIDENCE_CONFLICT")
        if outcome == "duplicate":
            return self._duplicate(evidence_id)
        return self._accepted(evidence_id)
