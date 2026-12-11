from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Mapping as _Mapping, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class PduType(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    PDU_TYPE_UNSPECIFIED: _ClassVar[PduType]
    PDU_TYPE_ENTITY_STATE: _ClassVar[PduType]

class TimeEncoding(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    TIME_ENCODING_UNSPECIFIED: _ClassVar[TimeEncoding]
    TIME_ENCODING_RFC3339_UTC: _ClassVar[TimeEncoding]
    TIME_ENCODING_DIS_TIMESTAMP: _ClassVar[TimeEncoding]

class Attestation(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    ATTESTATION_UNSPECIFIED: _ClassVar[Attestation]
    ATTESTATION_RECEIVER_OBSERVED: _ClassVar[Attestation]
    ATTESTATION_PRODUCER_ATTESTED: _ClassVar[Attestation]

class EventTimeBasis(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    EVENT_TIME_BASIS_UNSPECIFIED: _ClassVar[EventTimeBasis]
    EVENT_TIME_BASIS_PDU_TIMESTAMP: _ClassVar[EventTimeBasis]
    EVENT_TIME_BASIS_RECEIVER_ARRIVAL: _ClassVar[EventTimeBasis]
    EVENT_TIME_BASIS_SCENARIO_TICK: _ClassVar[EventTimeBasis]

class DeliveryMode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    DELIVERY_MODE_UNSPECIFIED: _ClassVar[DeliveryMode]
    DELIVERY_MODE_TX: _ClassVar[DeliveryMode]
    DELIVERY_MODE_RX: _ClassVar[DeliveryMode]
PDU_TYPE_UNSPECIFIED: PduType
PDU_TYPE_ENTITY_STATE: PduType
TIME_ENCODING_UNSPECIFIED: TimeEncoding
TIME_ENCODING_RFC3339_UTC: TimeEncoding
TIME_ENCODING_DIS_TIMESTAMP: TimeEncoding
ATTESTATION_UNSPECIFIED: Attestation
ATTESTATION_RECEIVER_OBSERVED: Attestation
ATTESTATION_PRODUCER_ATTESTED: Attestation
EVENT_TIME_BASIS_UNSPECIFIED: EventTimeBasis
EVENT_TIME_BASIS_PDU_TIMESTAMP: EventTimeBasis
EVENT_TIME_BASIS_RECEIVER_ARRIVAL: EventTimeBasis
EVENT_TIME_BASIS_SCENARIO_TICK: EventTimeBasis
DELIVERY_MODE_UNSPECIFIED: DeliveryMode
DELIVERY_MODE_TX: DeliveryMode
DELIVERY_MODE_RX: DeliveryMode

class CaptureRecord(_message.Message):
    __slots__ = ("capture_id", "session_id", "record_jcs")
    CAPTURE_ID_FIELD_NUMBER: _ClassVar[int]
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    RECORD_JCS_FIELD_NUMBER: _ClassVar[int]
    capture_id: str
    session_id: str
    record_jcs: bytes
    def __init__(self, capture_id: _Optional[str] = ..., session_id: _Optional[str] = ..., record_jcs: _Optional[bytes] = ...) -> None: ...

class TxExtent(_message.Message):
    __slots__ = ("byte_offset", "byte_length")
    BYTE_OFFSET_FIELD_NUMBER: _ClassVar[int]
    BYTE_LENGTH_FIELD_NUMBER: _ClassVar[int]
    byte_offset: int
    byte_length: int
    def __init__(self, byte_offset: _Optional[int] = ..., byte_length: _Optional[int] = ...) -> None: ...

class DualTime(_message.Message):
    __slots__ = ("event_utc", "ingest_utc")
    EVENT_UTC_FIELD_NUMBER: _ClassVar[int]
    INGEST_UTC_FIELD_NUMBER: _ClassVar[int]
    event_utc: str
    ingest_utc: str
    def __init__(self, event_utc: _Optional[str] = ..., ingest_utc: _Optional[str] = ...) -> None: ...

class Delivery(_message.Message):
    __slots__ = ("mode", "rx_sequence")
    MODE_FIELD_NUMBER: _ClassVar[int]
    RX_SEQUENCE_FIELD_NUMBER: _ClassVar[int]
    mode: DeliveryMode
    rx_sequence: int
    def __init__(self, mode: _Optional[_Union[DeliveryMode, str]] = ..., rx_sequence: _Optional[int] = ...) -> None: ...

class SourceEvidence(_message.Message):
    __slots__ = ("source_evidence_id", "capture_id", "ingest_attempt_id", "replay_attempt_id", "session_id", "record_index", "tick", "entity_id", "pdu_type", "observed_utc", "provenance_sha256", "manifest_sha256", "datagram_sha256", "tx_extent", "observed_dt_s", "time_encoding", "observation_reference", "dual_time", "delivery", "attestation", "arrival_offset_ns", "event_time_basis")
    SOURCE_EVIDENCE_ID_FIELD_NUMBER: _ClassVar[int]
    CAPTURE_ID_FIELD_NUMBER: _ClassVar[int]
    INGEST_ATTEMPT_ID_FIELD_NUMBER: _ClassVar[int]
    REPLAY_ATTEMPT_ID_FIELD_NUMBER: _ClassVar[int]
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    RECORD_INDEX_FIELD_NUMBER: _ClassVar[int]
    TICK_FIELD_NUMBER: _ClassVar[int]
    ENTITY_ID_FIELD_NUMBER: _ClassVar[int]
    PDU_TYPE_FIELD_NUMBER: _ClassVar[int]
    OBSERVED_UTC_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_SHA256_FIELD_NUMBER: _ClassVar[int]
    MANIFEST_SHA256_FIELD_NUMBER: _ClassVar[int]
    DATAGRAM_SHA256_FIELD_NUMBER: _ClassVar[int]
    TX_EXTENT_FIELD_NUMBER: _ClassVar[int]
    OBSERVED_DT_S_FIELD_NUMBER: _ClassVar[int]
    TIME_ENCODING_FIELD_NUMBER: _ClassVar[int]
    OBSERVATION_REFERENCE_FIELD_NUMBER: _ClassVar[int]
    DUAL_TIME_FIELD_NUMBER: _ClassVar[int]
    DELIVERY_FIELD_NUMBER: _ClassVar[int]
    ATTESTATION_FIELD_NUMBER: _ClassVar[int]
    ARRIVAL_OFFSET_NS_FIELD_NUMBER: _ClassVar[int]
    EVENT_TIME_BASIS_FIELD_NUMBER: _ClassVar[int]
    source_evidence_id: str
    capture_id: str
    ingest_attempt_id: str
    replay_attempt_id: str
    session_id: str
    record_index: int
    tick: int
    entity_id: str
    pdu_type: PduType
    observed_utc: str
    provenance_sha256: str
    manifest_sha256: str
    datagram_sha256: str
    tx_extent: TxExtent
    observed_dt_s: float
    time_encoding: TimeEncoding
    observation_reference: str
    dual_time: DualTime
    delivery: Delivery
    attestation: Attestation
    arrival_offset_ns: int
    event_time_basis: EventTimeBasis
    def __init__(self, source_evidence_id: _Optional[str] = ..., capture_id: _Optional[str] = ..., ingest_attempt_id: _Optional[str] = ..., replay_attempt_id: _Optional[str] = ..., session_id: _Optional[str] = ..., record_index: _Optional[int] = ..., tick: _Optional[int] = ..., entity_id: _Optional[str] = ..., pdu_type: _Optional[_Union[PduType, str]] = ..., observed_utc: _Optional[str] = ..., provenance_sha256: _Optional[str] = ..., manifest_sha256: _Optional[str] = ..., datagram_sha256: _Optional[str] = ..., tx_extent: _Optional[_Union[TxExtent, _Mapping]] = ..., observed_dt_s: _Optional[float] = ..., time_encoding: _Optional[_Union[TimeEncoding, str]] = ..., observation_reference: _Optional[str] = ..., dual_time: _Optional[_Union[DualTime, _Mapping]] = ..., delivery: _Optional[_Union[Delivery, _Mapping]] = ..., attestation: _Optional[_Union[Attestation, str]] = ..., arrival_offset_ns: _Optional[int] = ..., event_time_basis: _Optional[_Union[EventTimeBasis, str]] = ...) -> None: ...
