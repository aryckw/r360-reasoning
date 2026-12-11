# r360-reasoning Requirements

Each requirement carries the milestone at which it becomes active. `tools/trace.py` fails
the gate if an active requirement has no test referencing its ID.

## Boundary and intake

- REQ-REA-001 [M0]: The Reasoning Service shall not accept raw IQ through the canonical
  R360 evidence contract, and shall contain no signal-processing implementation.
- REQ-REA-002 [M0]: MQTT evidence intake shall be idempotent by evidence ID: a duplicate
  delivery shall create no second persisted record and no second downstream effect, and
  shall be counted.
- REQ-REA-003 [M0]: Structured mission and event history shall be persisted; raw RF shall
  not.
- REQ-REA-009 [M0]: The service shall expose gRPC health reporting service name, status,
  service version, contract version, producer git SHA and dual time.
- REQ-REA-010 [M0]: Evidence that cannot be correlated -- missing ID, evidence type, dual
  time, or with a confidence outside [0,1] -- shall be rejected with a typed reason rather
  than stored or repaired.
- REQ-REA-011 [M0]: The deduplication cache shall be bounded, and durable storage shall be
  the authority on whether an evidence ID has been seen.

## Source evidence intake (R360-DF-WP-002, additive; fabric-edges.md E4/E5 in the-readiness-360)

- REQ-REA-012 [M0]: Source capture records on `r360/v1/{session_id}/source/capture` shall be
  accepted only as canonical JSON of a valid `capture-record-v1` whose session matches the
  topic, stored once by `capture_id` with their exact bytes; a different record under a stored
  `capture_id` shall be refused `CAPTURE_RECORD_CONFLICT` and never overwrite it.
- REQ-REA-013 [M0]: Source evidence on `r360/v1/{session_id}/source/evidence` shall be validated
  in the E4 order (`INVALID_PAYLOAD`, `SESSION_MISMATCH`, `UNKNOWN_CAPTURE`,
  `CAPTURE_DIGEST_MISMATCH`, `SOURCE_EVIDENCE_CONFLICT`); every refusal of a payload that parses
  shall be counted against its (session, capture, ingest attempt), and none shall be stored. A
  capture refusal shall be counted against its (session, capture), and a payload that does not
  parse against its topic's session, so that every refusal is countable by reason (criterion 2.8).
- REQ-REA-014 [M0]: A source evidence row and its receipt shall commit in one transaction; a
  re-delivery with the same normalized content shall add no row and record a `duplicate`
  receipt; `store()` and the `derived_evidence` table shall be unchanged by the source tables.

## Reasoning (M8 and later)

- REQ-REA-004 [M8]: Deterministic rules and state machines shall remain distinct from
  LLM-generated explanations and hypotheses.
- REQ-REA-005 [M9]: Supporting and contradicting evidence shall both be representable on
  outcomes.
- REQ-REA-006 [M0]: An LLM result shall not mutate or replace source or derived evidence.
  The boundary is built and tested in M0 even though reasoning begins at M8, so that the
  adapter arrives into a constraint that already holds.
- REQ-REA-007 [M9]: MissionEpisode shall be a minimal grouping abstraction, not a full
  workflow ontology.
- REQ-REA-008 [M9]: Human-readable AAR text shall reference the structured outcome and
  evidence chain from which it was generated.

## Cross-repository requirements verified here

- REQ-INT-003 [M0]: Duplicate MQTT delivery shall not create duplicate persisted evidence.
  Proven here against a real broker and a real database, and again by `r360-integration`
  across the composed stack.
