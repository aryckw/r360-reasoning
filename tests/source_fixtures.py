"""Shared source capture and evidence fixtures for the R360-DF-WP-002 intake tests.

Not a test module.

The capture record is the one the WP-1 writer produced in the-readiness-360's committed evidence
(`docs/architecture/data-fabric/evidence/wp1/cap-wp1-a.capture.json`), byte for byte, with a
test-only `capture_id` substitution so each run can use fresh identifiers.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import rfc8785
from r360.source.v1 import source_pb2

WP1_RECORD = (
    '{"artifact":{"digest_scope":"receiver-artifact-bytes","format":"u64be-clock-u32be-length-pdu",'
    '"frame_clock":"arrival_offset_ns","path":"cap-wp1-a.artifact","sha256":'
    '"3c44ae19f493fe02104e24fea3eb01eb0ad76396d61b1f42c4f8783291d133cd"},"attestation":'
    '"receiver_observed","authoritative_start_utc":null,"capture_id":"cap-wp1-a","counts":'
    '{"by_pdu_type":{"detonation":1,"entity_state":2,"entity_state_update":1,"fire":1,"signal":1,'
    '"transmitter":1},"bytes_written":1191,"total":11,"undecodable":4},"declared_record_count":null,'
    '"dt_s":null,"first_arrival_utc":"2026-12-10T13:01:41.494163Z","input":{"address":"0.0.0.0",'
    '"interface":null,"kind":"dis_udp_endpoint","multicast_group":null,"port":3000},'
    '"last_arrival_utc":"2026-12-10T13:01:41.696590Z","producer":null,"producer_manifest":null,'
    '"receiver":{"container_image_digest":null,"decoder_revision":"fabric-capture@0.1.0+src.'
    "ffefae2b4817fd94e5f39d060571982175842672;dis_wire=the-world-state-adapter@"
    '5a96ce685b6dd085d76781f59728b07244eaf691","schema_revision":"capture-record-v1"},'
    '"record_version":"capture-record-v1","run_profile_ref":null,"scenario_ref":null,"seed":null,'
    '"session_id":"sess-wp1"}'
)


def capture_record(capture_id: str = "cap-wp1-a", session_id: str = "sess-wp1") -> dict[str, Any]:
    record: dict[str, Any] = json.loads(WP1_RECORD)
    record["capture_id"] = capture_id
    record["session_id"] = session_id
    return record


def record_jcs(record: dict[str, Any]) -> bytes:
    data: bytes = rfc8785.dumps(record)
    return data


def capture_payload(record: dict[str, Any], **override: str) -> bytes:
    message = source_pb2.CaptureRecord(
        capture_id=override.get("capture_id", record["capture_id"]),
        session_id=override.get("session_id", record["session_id"]),
        record_jcs=record_jcs(record),
    )
    return message.SerializeToString()


def evidence_message(
    record: dict[str, Any], index: int = 0, attempt: str = "ing-0001", **override: Any
) -> source_pb2.SourceEvidence:
    digest = hashlib.sha256(record_jcs(record)).hexdigest()
    message = source_pb2.SourceEvidence(
        source_evidence_id=f"se-{record['capture_id']}-{index}",
        capture_id=record["capture_id"],
        ingest_attempt_id=attempt,
        session_id=record["session_id"],
        record_index=index,
        entity_id="1:2:3",
        pdu_type=source_pb2.PDU_TYPE_ENTITY_STATE,
        observed_utc="2026-12-10T13:01:41.494163000Z",
        provenance_sha256="1" * 64,
        manifest_sha256=digest,
        datagram_sha256="2" * 64,
        time_encoding=source_pb2.TIME_ENCODING_RFC3339_UTC,
        observation_reference=f"dis/1/1:2:3@{index}",
        attestation=source_pb2.ATTESTATION_RECEIVER_OBSERVED,
        arrival_offset_ns=0,
        event_time_basis=source_pb2.EVENT_TIME_BASIS_RECEIVER_ARRIVAL,
    )
    message.tx_extent.byte_offset = 12
    message.tx_extent.byte_length = 144
    message.dual_time.event_utc = message.observed_utc
    message.dual_time.ingest_utc = "2026-12-10T14:00:00.000000Z"
    message.delivery.mode = source_pb2.DELIVERY_MODE_RX
    message.delivery.rx_sequence = index
    for key, value in override.items():
        setattr(message, key, value)
    return message


def capture_topic(session_id: str) -> str:
    return f"r360/v1/{session_id}/source/capture"


def evidence_topic(session_id: str) -> str:
    return f"r360/v1/{session_id}/source/evidence"
