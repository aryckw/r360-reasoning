# ADR-0002: Additive source evidence intake (R360-DF-WP-002)

Status: proposed with the-readiness-360 R360-DF-WP-002 (owner approval on the-readiness-360
issue #75 covers "coordinated existing Reasoning changes").

## Context

Phase 0 of the R360 data fabric (the-readiness-360 `docs/architecture/data-fabric/`) adds
receiver-side DIS source evidence. Its written contracts place the intake and persistence here
(fabric-edges.md E4, E5): `CaptureIntake` and `SourceEvidenceIntake` on two additive topics, and
four additive tables beside `derived_evidence`. The frozen contract tree (`contracts.lock`,
`proto_tree_sha256` b4ec52b6...) has no message for it: `EvidenceType` is closed.

## Decision

1. Vendor the additive package `r360.source.v1` and the two JSON Schemas it carries under
   `contracts/additive/`, pinned by `contracts-additive.lock` (`tools/additive_vendor.py`). The
   frozen tree and `contracts.lock` are untouched; `make contracts-verify` checks both.
2. Two new intakes in `intake/source_intake.py`, modelled on `EvidenceIntake` and reusing
   `IntakeResult` and `IntakeMetrics`. The store decides duplicates and conflicts durably.
3. Extend `EvidenceStore` additively (both implementations): `store_source_capture`,
   `get_source_capture`, `store_source_evidence` (row and receipt in one transaction),
   `record_source_rejection`, `source_evidence_count`. `store()`, `get()`, `count()` and the
   `derived_evidence` schema are unchanged.
4. New dependencies: `rfc8785` (the capture digest and the normalized content digest are defined
   over RFC 8785 bytes, so the consumer must produce identical bytes) and `jsonschema` with its
   pinned transitive packages (the intake validates `capture-record-v1` and `source-evidence-v1`
   rather than re-implementing them). Both are the versions the producer pins.
5. The service subscribes to `r360/v1/+/source/{capture,evidence}`; each payload's session is
   checked against its topic. The RF evidence path, topic and behaviour are unchanged.

## Consequences

No correlation, reasoning or derived evidence is produced from source evidence (Phase 0 negative
criteria). The query service of WP-3 reads these tables; WP-2's GetIngestProgress already does.
