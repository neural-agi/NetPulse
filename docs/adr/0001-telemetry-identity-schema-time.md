# ADR 0001: Telemetry identity, schema, and time semantics

Status: Accepted  
Date: 2026-12-12  
Relates to: INV-01, INV-02, INV-04, INV-05, INV-06, INV-10, OD-03, OD-04, OD-11, R-03, R-08

## Context

Telemetry must remain attributable to an authenticated device, retryable without duplication, and interpretable against the configuration effective when measured. The logical data contract is approved in part, but physical schema, indexes, and retention remain open. This record does not define SQL, a migration, or a final database schema.

## Requirements

- Derive `device_id` and tenant from the authenticated credential and server-side mapping. Reject a client-supplied identity that does not match. The server derives `data_origin` from trusted enrollment; simulated and real observations remain distinguishable.
- Create `observation_id` when measurement is created and reuse it for every retry. Logical uniqueness includes authenticated device identity. If time partitioning is chosen, a PostgreSQL unique constraint on a partitioned table must include its partition key.
- Every observation carries a mandatory `configuration_version`. Server-side configuration history includes effective-time information sufficient to reconstruct the configuration and schedule applicable to each historical cycle.
- Server assigns `received_at`; ignore or reject a client-supplied value rather than treating it as authoritative.
- Use UTC, timezone-aware wall-clock timestamps; use a monotonic clock only for elapsed durations. A monotonic value is never UTC. Device time is untrusted; retain event and server receipt times and flag skew under the policy recorded in OD-11.
- Validate each observation in a batch and return per-observation results. Support partial acceptance, retryable and non-retryable errors, and durable acknowledgement only after persistence.
- Accept valid observations no more than seven days after `scheduled_at`, inclusive of the seven-day boundary. Recalculate affected historical rollups for accepted late data. Reject observations older than seven days with an explicit `too_old` result and report them; never silently discard late data. Validate the scheduled timestamp and age against the server's receipt time under the accepted policy; reject malformed or unverifiable timestamps explicitly.

## Proposed logical fields and semantics

This list describes the data contract, not a physical schema:

| Field/group | Purpose and semantics |
|---|---|
| `schema_version` | Identifies the payload contract version for validation and evolution. |
| `device_id` | Server-resolved authenticated device identity; not trusted from payload. |
| `observation_id` | Stable identifier generated at observation creation and reused on retry. |
| `destination_id`, `probe_type` | Identify the configured target and measurement method. |
| `scheduled_at` | UTC scheduled cycle/slot time and reference timestamp for the seven-day late-data window. |
| `measured_at` | UTC event time reported for the measurement; device clock is untrusted. |
| `received_at` | UTC server-assigned receipt time; excluded from comparison of client payloads. |
| `configuration_version` | Mandatory reference to configuration effective for the observation. |
| `probe_status` | Actual outcome (`success`, `failure`, or `unsupported`); never a synthetic missing record. |
| Protocol-specific measurement data | Measurement-specific results and units, validated by probe type. |
| Actual attempts and ordered results | Record what was performed; preserve send order and loss markers. Do not imply requested attempts occurred. |
| Agent/configuration metadata | Relevant client-originated version/capability metadata that affects interpretation; avoid secrets and unnecessary personal data. |

The exact field encoding, bounds, schema evolution policy, physical tables, indexes, and partitioning require later review and query evidence. The brief's candidate index is only a candidate (OD-03).

## Retry, idempotency, and payload comparison

The logical identity is the pair `(authenticated device identity, observation_id)`:

- Same authenticated device and observation ID with an identical payload: return the existing result without inserting another observation.
- Same authenticated device and observation ID with a conflicting payload: reject the new payload and record an integrity conflict. Do not overwrite the accepted observation.
- The same observation ID from different authenticated devices identifies separate device-scoped observations.
- Do not use last-write-wins behavior.

Payload comparison and hashing require deterministic canonicalization. Exclude server-generated fields such as `received_at`; include client-originated fields that affect observation meaning. Device identity, tenant, and `data_origin` remain server-authoritative and are not accepted from client payloads. Exact canonical serialization, hash algorithm, and versioning are deferred to API/schema design; this ADR does not select or finalize them.

## Late data and local spool

The accepted initial late-data window is at most seven days after `scheduled_at`, inclusive. Valid accepted late data triggers recalculation of affected historical rollups. Older observations receive an explicit `too_old` rejection and are reported; they are not silently discarded. Timestamp validation and stable error/result details belong to API design, consistent with this policy.

The project brief specifies a **500 MB per-agent provisional starting spool limit**. Proposed behavior is oldest-first replay, bounded retries, persistence across restart, and explicit reporting of any dropped data. At an assumed 0.5–1 KB per observation, the planning estimate is approximately 8.7–17.4 days. This is unmeasured: actual storage usage and retention depend on serialization, metadata, filesystem overhead, and measurement. The 500 MB limit is not benchmark-validated.

## Options considered

1. Simplest: one logical observation per scheduled probe cycle with attempts embedded in the record; choose physical schema only when implementation and query needs are known.
2. Accepted: preserve a versioned logical observation contract, device-scoped identity, deterministic-comparison requirement, ordered attempts, and explicit retry outcomes while deferring physical schema and indexes.
3. Partition immediately and select indexes now; this adds uniqueness constraints and operational complexity without measured need.

## Decision

The owner accepts option 2 with the revisions recorded here. The system will use authenticated device-scoped observation identity; return existing results for identical retries; reject and record integrity conflicts for conflicting retries; and never use last-write-wins. Payload comparison requires deterministic canonicalization with server-generated fields excluded and meaningful client-originated fields included, while exact serialization and hashing remain deferred. The accepted late-data policy is inclusive through seven days after `scheduled_at`, followed by explicit `too_old` rejection and reporting. The local spool starts with a provisional 500 MB per-agent limit, with capacity arithmetic treated as an unmeasured estimate. Physical layout and indexing remain deferred; if partitioning is later selected, uniqueness must include the partition key and device identity.

## Consequences

Retries can be safely recognized as the same device-scoped observation, conflicting retries cannot silently replace accepted data, and late records can revise historical summaries. Server-side configuration history is required for historical coverage. Clock skew can affect event ordering, so receive time remains separately available. Physical database choices, canonical serialization/hash details, error encoding, and timestamp validation implementation remain deferred; these details do not reopen the accepted policy above.

## Verification

Before implementation, tests should cover mismatched identity, identical duplicate and conflicting retries, same IDs across devices, deterministic payload comparison that excludes `received_at`, partial batch results, commit-before-ack, malformed timestamps, the inclusive seven-day boundary, `too_old` rejection/reporting, and configuration-history reconstruction. PostgreSQL uniqueness behavior must be tested against real PostgreSQL. These are future implementation checks; no schema or tests are part of this documentation task.

## Learning note

An idempotency key lets a retry repeat delivery without repeating the logical write. Device-scoped identity avoids collisions across devices. Canonicalization makes semantically identical payloads comparable, while server-owned receipt and identity fields must stay outside client comparison. Event and receipt times differ because queues delay delivery and clocks drift. Owner explain-back: Why include device identity in uniqueness? Why exclude `received_at` from client comparison? What does partitioning do to a unique constraint?
