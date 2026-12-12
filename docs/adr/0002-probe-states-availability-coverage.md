# ADR 0002: Probe states, availability, and coverage

Status: Accepted  
Date: 2026-12-12  
Relates to: INV-03, INV-06, INV-07, INV-08, INV-09, INV-10, OD-05, OD-07, R-03

## Context

A trustworthy dashboard must distinguish an executed result from a missing scheduled cycle. Availability describes outcomes among executed supported probes; coverage describes whether expected work produced an accepted observation. These measures must be shown together. Incident detection and outage confirmation are deferred from the MVP.

## Requirements

- The defined states are `success`, `failure`, `unsupported`, and server-derived `not_observed`. A timeout, including gateway timeout, is `failure`.
- Never upload a synthetic `not_observed` observation. Derive missing cycles from the expected schedule and server-side configuration history.
- Expected cycles span enrollment through revocation regardless of sleep, connectivity, or reporting. Reconstruct schedules using configuration history and effective times.
- Keep availability and coverage separate and present them together. Unsupported and missing observations are never successes. Availability distinguishes successful and failed supported probes.
- One cycle every 30 seconds; roughly 10 ICMP echo attempts; initial total deadline 15 seconds. Record actual performed attempts, not requested attempts. Preserve RTT results in send order, with `null` for packet loss. No overlapping cycles per probe and no catch-up backlog.
- Server computes summary statistics from submitted attempts; client aggregates are not authoritative.

## Accepted interpretation

### Probe states and schedule

`success` and `failure` describe performed probes. `unsupported` describes a configured probe the agent cannot perform. It is represented as capability information, not fabricated for each absent scheduled cycle. `not_observed` is a derived schedule gap and has no uploaded observation row. These concepts remain distinct: a missing observation says no accepted result arrived; unsupported says the probe cannot be performed; failure says it ran and failed; packet loss counts individual attempts within a probe observation.

For device *d*, probe *p*, and window *W*:

```
expected = scheduled slots in W from enrollment up to (but not including) revocation,
           according to server-side configuration and capability history
eligible_expected = expected slots excluding server-validated unsupported periods
coverage = accepted observations for eligible expected slots / eligible_expected
availability = successful supported executed observations /
               (successful + failed supported executed observations)
```

If `eligible_expected` is zero, coverage is null. If no supported probe executed, availability is null. A late accepted observation can revise past coverage and derived rollups.

The owner accepts the OD-05 treatment: exclude server-validated unsupported slots from eligible expected cycles and report unsupported capability separately. Capability declarations require effective timestamps. Configuration and capability changes apply only to their effective historical periods; they do not retroactively alter unrelated periods. Server-side validation must prevent arbitrary unsupported declarations from artificially improving coverage. Exact validation mechanics remain for implementation design.

Sleeping devices and stopped agents remain within scheduled expected cycles whenever the probe is supported; absent observations reduce coverage, not availability.

### ICMP burst completion and packet loss

A burst observation is `success` if at least one echo attempt receives a successful reply; it is `failure` if zero attempts receive successful replies. Packet loss remains a separate attempt-level metric: lost attempts divided by actual attempts performed. Observation availability must be presented with packet loss and must not conceal severe loss. Availability can be 100% while packet loss is severe—for example, every burst has at least one reply while most individual attempts are lost. Do not infer zero loss from a successful observation.

Reaching the deadline before all requested attempts finish records only actual attempts; remaining attempts are unperformed, not lost. A partially completed burst is still an observation with its actual attempt list and outcome. A burst completing all attempts is fully completed. Do not encode unperformed attempts as packet loss.

### RTT and IPDV

The owner selected standards-based packet delay variation (IPDV) as a distinct future metric. RFC 3393 defines IP Packet Delay Variation using differences between selected packets' one-way delays. NetPulse's current ICMP measurements record round-trip time (RTT), not one-way delay; RTT samples do not establish RFC 3393 compliance and must not be labeled or presented as RFC 3393 IPDV.

For the MVP, retain ordered RTT samples and packet-loss markers. Do not use the previously proposed mean absolute adjacent RTT difference as the selected IPDV metric. Genuine RFC 3393-style IPDV is deferred and would require a suitable controlled measurement endpoint, appropriate timestamps, and a documented measurement methodology. No synchronized measurement architecture or receiver-side timestamp support at arbitrary internet destinations is assumed. RTT and IPDV remain distinct metrics. A missing packet in a selected IPDV pair makes that pair's IPDV undefined, consistent with RFC 3393.

## Numerical examples (illustrative)

For compact arithmetic, examples use one expected cycle per interval and assume no late data unless stated.

| Scenario | Expected / observed | Coverage | Availability |
|---|---:|---:|---:|
| Sleeping device for 4 of 10 scheduled cycles; 6 successful reports | 10 / 6 | 60% | 100% (6/6 executed) |
| Agent stopped for 10 scheduled cycles; no reports | 10 / 0 | 0% | null (no execution) |
| Probe unsupported for 10 cycles | 0 eligible / 0 observed; 10 shown separately as unsupported | null | null |
| Gateway timeout, followed by 9 successful supported probes | 10 / 10 | 100% | 90% (9/10); timeout is failure; gateway health may be unknown |
| Severe packet loss: 10 bursts, each with 10 attempts and 9 lost; each burst has one reply | 10 / 10 | 100% | 100% (10/10); attempt packet loss is 90% and shown separately |
| Device resumes after 10 offline cycles; those 10 are missing, then 2 successful reports | 12 / 2 | 16.7% | 100% (2/2); no catch-up burst |

These examples illustrate accepted definitions, not implemented output.

## Options considered

1. Simplest: define missing cycles from the schedule and report execution outcomes separately.
2. Accepted: use schedule-derived coverage and supported-execution availability, excluding server-validated unsupported periods and showing unsupported capability separately; report packet loss alongside availability.
3. Count missing or unsupported cycles as failures in availability; this conflates execution with outcome and can imply a probe ran when it did not.
4. Use an RTT-derived adjacent-difference estimate as IPDV; rejected because RTT is not one-way delay and does not establish RFC 3393 compliance.
5. Defer IPDV until a suitable controlled endpoint and measurement methodology exist; accepted for the MVP.

## Decision

The owner accepts this ADR. The system will derive missing cycles from effective-time schedules and compute coverage over eligible expected cycles after excluding server-validated unsupported periods; unsupported capability remains separately visible. ICMP burst success requires at least one successful reply, while zero replies is failure; packet loss is independent and must remain visible alongside availability. The MVP retains RTT and loss data and does not claim RFC 3393 compliance or derive IPDV from RTT. Standards-based IPDV is deferred until an appropriate controlled measurement endpoint, timestamps, and methodology are defined. Incident detection and outage confirmation remain outside the MVP.

## Consequences

The server needs effective-time configuration and capability history to rebuild expected slots and validate unsupported declarations. Offline periods reduce coverage even when all executed probes succeed. Packet loss is an attempt-level metric and can be severe while observation availability remains 100%, so the presentation must show both. IPDV cannot be inferred from the MVP's RTT-only measurements; future work requires measurement design and validation before implementation.

## Verification

Future tests should cover schedule and capability changes with effective timestamps, enrollment/revocation bounds, sleeping and stopped agents, validation of unsupported declarations, gateway timeouts, severe packet loss with successful bursts, partial deadline bursts, resume without catch-up, late-data recomputation, and RTT/IPDV metric separation. No application tests are part of this documentation task.

## Learning note

Coverage asks whether eligible expected measurements arrived; availability asks whether executed supported measurements succeeded. ICMP packet loss counts attempts within observations. RTT is round-trip time; RFC 3393 IPDV uses differences in one-way delay, so the metrics are not interchangeable. Owner explain-back: Why can availability be 100% when packet loss is severe? Why is unsupported distinct from missing? Why can't RTT samples alone establish RFC 3393 IPDV?
