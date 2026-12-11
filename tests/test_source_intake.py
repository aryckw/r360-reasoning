"""R360-DF-WP-002 source intake (fabric-edges.md E4, E5) against the in-memory store.

REQ-REA-012 capture records, REQ-REA-013 ordered evidence refusals and attribution, REQ-REA-014
duplicates, receipts and the unchanged derived-evidence path. The same operations run against
PostgreSQL in tests/integration/test_source_store_postgres.py.
"""

from __future__ import annotations

import json

import pytest
import rfc8785
from r360.source.v1 import source_pb2
from r360_reasoning.intake import source_intake
from r360_reasoning.intake.consumer import EvidenceIntake
from r360_reasoning.intake.source_intake import (
    CaptureIntake,
    SourceEvidenceIntake,
    _Invalid,
    capture_row,
    content_sha256,
    evidence_document,
    source_input,
    topic_session,
)
from r360_reasoning.storage.evidence_store import InMemoryEvidenceStore
from source_fixtures import (
    capture_payload,
    capture_record,
    capture_topic,
    evidence_message,
    evidence_topic,
    record_jcs,
)
from test_idempotent_intake import make_evidence


@pytest.fixture
def store() -> InMemoryEvidenceStore:
    return InMemoryEvidenceStore()


def stored_capture(store: InMemoryEvidenceStore) -> dict[str, object]:
    record = capture_record()
    result = CaptureIntake(store).handle_payload(capture_payload(record), capture_topic("sess-wp1"))
    assert result.accepted
    return record


def test_capture_record_is_stored_with_its_exact_bytes(store: InMemoryEvidenceStore) -> None:
    """REQ-REA-012: record_jcs is the authority; columns are extracted from it."""
    record = stored_capture(store)
    row = store.get_source_capture("cap-wp1-a")
    assert row is not None
    assert row.record_jcs == record_jcs(record)
    assert row.counts_total == 11 and row.attestation == "receiver_observed"
    assert row.source_input == "dis_udp_endpoint 0.0.0.0:3000"
    assert row.container_image_digest is None


def test_identical_capture_is_a_duplicate_and_a_different_one_never_overwrites(
    store: InMemoryEvidenceStore,
) -> None:
    """REQ-REA-012: identical bytes are a duplicate; different bytes are CAPTURE_RECORD_CONFLICT."""
    record = stored_capture(store)
    intake = CaptureIntake(store)
    assert intake.handle_payload(capture_payload(record), capture_topic("sess-wp1")).duplicate
    changed = dict(record, last_arrival_utc="2026-12-10T13:01:42.000000Z")
    result = intake.handle_payload(capture_payload(changed), capture_topic("sess-wp1"))
    assert result.rejected_reason == "CAPTURE_RECORD_CONFLICT"
    row = store.get_source_capture("cap-wp1-a")
    assert row is not None and row.record_jcs == record_jcs(record)
    assert store.rejections() == {("sess-wp1", "cap-wp1-a", "", "CAPTURE_RECORD_CONFLICT"): 1}


@pytest.mark.parametrize(
    "case",
    ["garbage", "not_canonical", "schema_invalid", "id_mismatch", "session_in_record_mismatch"],
)
def test_capture_invalid_payload(store: InMemoryEvidenceStore, case: str) -> None:
    """REQ-REA-012: anything but canonical JSON of a valid capture record is INVALID_PAYLOAD."""
    record = capture_record()
    payloads = {
        "garbage": b"\xff\x00not protobuf",
        "not_canonical": source_pb2.CaptureRecord(
            capture_id="cap-wp1-a", session_id="sess-wp1", record_jcs=json.dumps(record).encode()
        ).SerializeToString(),
        "schema_invalid": source_pb2.CaptureRecord(
            capture_id="cap-wp1-a",
            session_id="sess-wp1",
            record_jcs=record_jcs({**record, "completeness": 1.0}),
        ).SerializeToString(),
        "id_mismatch": capture_payload(record, capture_id="cap-other"),
        "session_in_record_mismatch": capture_payload(record, session_id="sess-other"),
    }
    intake = CaptureIntake(store)
    topic = capture_topic("sess-other" if case == "session_in_record_mismatch" else "sess-wp1")
    result = intake.handle_payload(payloads[case], topic)
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.get_source_capture("cap-wp1-a") is None
    assert intake.metrics.rejected_by_reason == {"INVALID_PAYLOAD": 1}
    # criterion 2.8: also counted by reason for E4-COMPLETION, with no attempt
    # (capture records carry none)
    ((key, count),) = store.rejections().items()
    assert (key[2], key[3], count) == ("", "INVALID_PAYLOAD", 1)
    if case == "garbage":
        assert key == ("sess-wp1", "", "", "INVALID_PAYLOAD")


def test_capture_session_mismatch(store: InMemoryEvidenceStore) -> None:
    result = CaptureIntake(store).handle_payload(
        capture_payload(capture_record()), capture_topic("sess-elsewhere")
    )
    assert result.rejected_reason == "SESSION_MISMATCH"
    assert store.get_source_capture("cap-wp1-a") is None
    assert store.rejections() == {("sess-wp1", "cap-wp1-a", "", "SESSION_MISMATCH"): 1}


def test_evidence_is_accepted_with_one_receipt(store: InMemoryEvidenceStore) -> None:
    """REQ-REA-014: row and receipt; a redelivery in the same attempt adds neither."""
    record = stored_capture(store)
    intake = SourceEvidenceIntake(store)
    payload = evidence_message(record).SerializeToString()
    assert intake.handle_payload(payload, evidence_topic("sess-wp1")).accepted
    assert intake.handle_payload(payload, evidence_topic("sess-wp1")).duplicate
    assert store.source_evidence_count("cap-wp1-a") == 1
    assert store.receipts("ing-0001") == {"se-cap-wp1-a-0": "accepted"}


def test_second_attempt_records_duplicate_receipts_and_no_new_row(
    store: InMemoryEvidenceStore,
) -> None:
    """REQ-REA-014, criterion 2.9: per-attempt fields differ, normalized content does not."""
    record = stored_capture(store)
    intake = SourceEvidenceIntake(store)
    first = evidence_message(record, attempt="ing-0001")
    second = evidence_message(record, attempt="ing-0002")
    second.dual_time.ingest_utc = "2026-12-10T15:00:00.000000Z"
    second.replay_attempt_id = "rpl-0009"
    assert intake.handle_payload(first.SerializeToString(), evidence_topic("sess-wp1")).accepted
    assert intake.handle_payload(second.SerializeToString(), evidence_topic("sess-wp1")).duplicate
    assert store.source_evidence_count("cap-wp1-a") == 1
    assert store.receipts("ing-0002") == {"se-cap-wp1-a-0": "duplicate"}
    assert content_sha256(evidence_document(first)) == content_sha256(evidence_document(second))


def test_conflicting_evidence_is_refused_and_never_overwrites(store: InMemoryEvidenceStore) -> None:
    """REQ-REA-013: same ID, different normalized content -> SOURCE_EVIDENCE_CONFLICT."""
    record = stored_capture(store)
    intake = SourceEvidenceIntake(store)
    intake.handle_payload(evidence_message(record).SerializeToString(), evidence_topic("sess-wp1"))
    changed = evidence_message(record, attempt="ing-0002", entity_id="1:2:4")
    result = intake.handle_payload(changed.SerializeToString(), evidence_topic("sess-wp1"))
    assert result.rejected_reason == "SOURCE_EVIDENCE_CONFLICT"
    assert store.receipts("ing-0002") == {}
    assert store.rejections() == {
        ("sess-wp1", "cap-wp1-a", "ing-0002", "SOURCE_EVIDENCE_CONFLICT"): 1
    }


def test_refusals_follow_the_e4_order_and_are_attributed(store: InMemoryEvidenceStore) -> None:
    """REQ-REA-013: each refusal is typed, counted against its tuple and never stored."""
    record = capture_record()
    intake = SourceEvidenceIntake(store)
    early = evidence_message(record, attempt="ing-early")
    assert (
        intake.handle_payload(early.SerializeToString(), evidence_topic("sess-wp1")).rejected_reason
        == "UNKNOWN_CAPTURE"
    )
    stored_capture(store)
    wrong_digest = evidence_message(record, attempt="ing-x", manifest_sha256="f" * 64)
    wrong_session = evidence_message(record, attempt="ing-x")
    unspecified = evidence_message(record, attempt="ing-x", pdu_type=0)
    out_of_schema = evidence_message(record, attempt="ing-x", ingest_attempt_id="no-prefix")
    results = [
        intake.handle_payload(wrong_digest.SerializeToString(), evidence_topic("sess-wp1")),
        intake.handle_payload(wrong_session.SerializeToString(), evidence_topic("sess-other")),
        intake.handle_payload(unspecified.SerializeToString(), evidence_topic("sess-wp1")),
        intake.handle_payload(out_of_schema.SerializeToString(), evidence_topic("sess-wp1")),
    ]
    assert [r.rejected_reason for r in results] == [
        "CAPTURE_DIGEST_MISMATCH",
        "SESSION_MISMATCH",
        "INVALID_PAYLOAD",
        "INVALID_PAYLOAD",
    ]
    assert store.source_evidence_count("cap-wp1-a") == 0
    assert store.rejections() == {
        ("sess-wp1", "cap-wp1-a", "ing-early", "UNKNOWN_CAPTURE"): 1,
        ("sess-wp1", "cap-wp1-a", "ing-x", "CAPTURE_DIGEST_MISMATCH"): 1,
        ("sess-wp1", "cap-wp1-a", "ing-x", "SESSION_MISMATCH"): 1,
        ("sess-wp1", "cap-wp1-a", "ing-x", "INVALID_PAYLOAD"): 1,
        ("sess-wp1", "cap-wp1-a", "no-prefix", "INVALID_PAYLOAD"): 1,
    }


@pytest.mark.parametrize(
    "override",
    [
        {"pdu_type": 99},
        {"attestation": 42},
        {"observed_utc": "not-a-date"},
        {"observed_utc": "2026-13-40T25:61:00Z"},
        {"delivery_mode": 7},
        {"ingest_utc": "2026-12-10 14:00"},
        {"observed_utc": "2026-12-10T13:01:41.494163+00:60"},
        {"observed_utc": "2026-12-10T13:01:41.494163+24:00"},
    ],
)
def test_unknown_enum_or_bad_date_time_is_invalid_payload(
    store: InMemoryEvidenceStore, override: dict[str, object]
) -> None:
    """REQ-REA-013: an unknown enum number or a malformed date-time is INVALID_PAYLOAD, never an
    exception out of the MQTT callback and never stored."""
    record = stored_capture(store)
    intake = SourceEvidenceIntake(store)
    message = evidence_message(record, attempt="ing-bad")
    if "delivery_mode" in override:
        message.delivery.mode = override.pop("delivery_mode")  # type: ignore[assignment]
    if "ingest_utc" in override:
        message.dual_time.ingest_utc = override.pop("ingest_utc")  # type: ignore[assignment]
    for key, value in override.items():
        setattr(message, key, value)
    result = intake.handle_payload(message.SerializeToString(), evidence_topic("sess-wp1"))
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.source_evidence_count("cap-wp1-a") == 0
    assert intake.handle_payload(
        evidence_message(record).SerializeToString(), evidence_topic("sess-wp1")
    ).accepted


def test_unparseable_evidence_is_attributed_to_the_topic_session(
    store: InMemoryEvidenceStore,
) -> None:
    """REQ-REA-013 (F32, criterion 2.8): no payload identity, so it is counted against the topic's
    session only, besides the global metric."""
    intake = SourceEvidenceIntake(store)
    result = intake.handle_payload(b"\xff\xff\xff", evidence_topic("sess-wp1"))
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.rejections() == {("sess-wp1", "", "", "INVALID_PAYLOAD"): 1}
    assert intake.metrics.as_dict()["rejected_invalid_payload"] == 1


@pytest.mark.parametrize("topic_kind", ["capture", "evidence"])
def test_parsed_payload_without_usable_identity_counts_for_the_topic_session(
    store: InMemoryEvidenceStore, topic_kind: str
) -> None:
    """Criterion 2.8 (WP2-012): an empty protobuf message parses but has no usable identity, so its
    INVALID_PAYLOAD is counted against the delivery topic's session."""
    if topic_kind == "capture":
        result = CaptureIntake(store).handle_payload(b"", capture_topic("sess-wp1"))
    else:
        result = SourceEvidenceIntake(store).handle_payload(b"", evidence_topic("sess-wp1"))
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.rejections() == {("sess-wp1", "", "", "INVALID_PAYLOAD"): 1}


def test_trailing_lf_session_is_invalid_payload_for_the_topic_session(
    store: InMemoryEvidenceStore,
) -> None:
    """WP2-014: a session with a trailing LF fails the whole-string pattern: INVALID_PAYLOAD, not a
    later check, and counted against the topic's session."""
    record = stored_capture(store)
    message = evidence_message(record, attempt="ing-lf", session_id="sess-wp1\n")
    result = SourceEvidenceIntake(store).handle_payload(
        message.SerializeToString(), evidence_topic("sess-wp1")
    )
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.rejections() == {("sess-wp1", "", "", "INVALID_PAYLOAD"): 1}
    assert store.source_evidence_count("cap-wp1-a") == 0


SAFE_MAX = 2**53 - 1  # RFC 8785 / I-JSON integer domain


def _raw_capture(record: dict[str, object]) -> bytes:
    """Capture payload whose record_jcs is sorted compact JSON (equal to JCS for this fixture) but
    can hold integers outside the JCS domain, which rfc8785.dumps itself refuses to produce."""
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return source_pb2.CaptureRecord(
        capture_id=str(record["capture_id"]),
        session_id=str(record["session_id"]),
        record_jcs=text.encode(),
    ).SerializeToString()


@pytest.mark.parametrize(
    "path",
    [("counts", "total"), ("counts", "bytes_written"), ("counts", "by_pdu_type", "entity_state")],
)
def test_capture_outside_jcs_domain_is_invalid_payload(
    store: InMemoryEvidenceStore, path: tuple[str, ...]
) -> None:
    """Issue #2 AC1/AC3/AC4: an integer of 2**53 is INVALID_PAYLOAD, attributed, nothing stored; the
    boundary 2**53 - 1 is a valid capture; the next valid capture is stored."""
    record = capture_record()
    node = record
    for key in path[:-1]:
        node = node[key]  # type: ignore[assignment]
    node[path[-1]] = SAFE_MAX + 1  # type: ignore[index]
    with pytest.raises(_Invalid, match="RFC 8785 domain"):
        capture_row(_jcs_of(record), "cap-wp1-a", "sess-wp1")
    intake = CaptureIntake(store)
    result = intake.handle_payload(_raw_capture(record), capture_topic("sess-wp1"))
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.get_source_capture("cap-wp1-a") is None
    assert store.rejections() == {("sess-wp1", "cap-wp1-a", "", "INVALID_PAYLOAD"): 1}
    assert intake.metrics.rejected_by_reason == {"INVALID_PAYLOAD": 1}
    node[path[-1]] = SAFE_MAX  # type: ignore[index]
    assert intake.handle_payload(_raw_capture(record), capture_topic("sess-wp1")).accepted
    assert intake.handle_payload(_raw_capture(record), capture_topic("sess-wp1")).duplicate


def _jcs_of(record: dict[str, object]) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def test_evidence_outside_jcs_domain_is_invalid_payload_and_intake_continues(
    store: InMemoryEvidenceStore,
) -> None:
    """Issue #2 AC2/AC3/AC4: delivery.rx_sequence = 2**53 (outside the normalized hash, inside the
    stored document) is INVALID_PAYLOAD with no row and no receipt, attributed to its tuple;
    2**53 - 1 is accepted; a redelivery is a duplicate; the RF path still consumes."""
    record = stored_capture(store)
    intake = SourceEvidenceIntake(store)
    bad = evidence_message(record, attempt="ing-big")
    bad.delivery.rx_sequence = SAFE_MAX + 1
    result = intake.handle_payload(bad.SerializeToString(), evidence_topic("sess-wp1"))
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.source_evidence_count("cap-wp1-a") == 0
    assert store.receipts("ing-big") == {}
    assert store.rejections() == {("sess-wp1", "cap-wp1-a", "ing-big", "INVALID_PAYLOAD"): 1}
    assert intake.metrics.rejected_by_reason == {"INVALID_PAYLOAD": 1}
    edge = evidence_message(record, attempt="ing-edge")
    edge.delivery.rx_sequence = SAFE_MAX
    assert intake.handle_payload(edge.SerializeToString(), evidence_topic("sess-wp1")).accepted
    assert intake.handle_payload(edge.SerializeToString(), evidence_topic("sess-wp1")).duplicate
    assert store.receipts("ing-edge") == {"se-cap-wp1-a-0": "accepted"}
    assert EvidenceIntake(store).handle_payload(make_evidence().SerializeToString()).accepted
    assert store.count() == 1


@pytest.mark.parametrize(
    "error",
    [
        rfc8785.FloatDomainError(float("inf")),
        rfc8785.CanonicalizationError("unsupported type"),
    ],
)
def test_every_canonicalization_error_is_invalid_payload(
    store: InMemoryEvidenceStore, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Issue #2 AC4: the whole rfc8785.CanonicalizationError family maps to INVALID_PAYLOAD."""
    record = stored_capture(store)

    def refuse(_: object) -> bytes:
        raise error

    monkeypatch.setattr(source_intake, "jcs", refuse)
    result = SourceEvidenceIntake(store).handle_payload(
        evidence_message(record).SerializeToString(), evidence_topic("sess-wp1")
    )
    assert result.rejected_reason == "INVALID_PAYLOAD"
    assert store.source_evidence_count("cap-wp1-a") == 0


def test_unrelated_failures_are_not_swallowed(
    store: InMemoryEvidenceStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #2 scope: only canonicalization-domain errors become INVALID_PAYLOAD."""
    record = stored_capture(store)

    def broken(_: object) -> bytes:
        raise RuntimeError("programming error")

    monkeypatch.setattr(source_intake, "jcs", broken)
    with pytest.raises(RuntimeError):
        SourceEvidenceIntake(store).handle_payload(
            evidence_message(record).SerializeToString(), evidence_topic("sess-wp1")
        )


def test_derived_evidence_path_is_unchanged_beside_source_tables(
    store: InMemoryEvidenceStore,
) -> None:
    """REQ-REA-014, criterion 2.13: store() and count() see only derived evidence."""
    record = stored_capture(store)
    SourceEvidenceIntake(store).handle_payload(
        evidence_message(record).SerializeToString(), evidence_topic("sess-wp1")
    )
    intake = EvidenceIntake(store)
    assert intake.handle_payload(make_evidence().SerializeToString()).accepted
    assert store.count() == 1


def test_topic_session_and_source_input() -> None:
    assert topic_session("r360/v1/sess-a/source/capture") == "sess-a"
    assert topic_session("r360/v1/sess-a/rf/evidence") is None
    assert topic_session("r360/v1//source/evidence") is None
    multicast = capture_record()
    multicast["input"] = dict(multicast["input"], multicast_group="239.1.2.3", port=3001)
    assert source_input(multicast) == "dis_udp_endpoint 239.1.2.3:3001"
    file_input = dict(capture_record())
    file_input["input"] = {
        "kind": "native_recording_file",
        "path": "in/a.jsonl",
        "file_sha256": "0" * 64,
    }
    assert source_input(file_input) == "native_recording_file in/a.jsonl"
