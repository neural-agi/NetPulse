# NetPulse — Project Brief

| | |
|---|---|
| **Project** | NetPulse — Internet Reliability Intelligence Platform |
| **Document version** | 2.0 (2026-12-12) |
| **Status** | Pre-implementation — Phase 0 (architecture and documentation) |
| **Owner** | Project owner (a student engineer; the only person who can approve anything tagged Open or Proposed) |
| **Companion documents** | `AGENTS.md` (how work is done) · `docs/adr/` (decisions) · `README.md` (what actually exists today) |
| **Audience** | The owner (who is learning from this project), AI coding agents, reviewers, future readers |

---

## 0. How to read this document

### 0.1 Status tags

Every requirement carries one of three tags. The tag controls what an implementer may do with it.

| Tag | Meaning | What an implementer may do |
|---|---|---|
| **[Approved]** | Decided by the owner. Binding. | Implement it. Never silently change it. |
| **[Proposed]** | A recommended default written to make progress possible. Not yet accepted. | Implement only after the owner accepts it (usually by accepting an ADR), or when the owner tells you to proceed with it. |
| **[Open]** | Unresolved. | Do not assume an answer. Raise it, recommend an option, and wait. |

Anything with no tag in sections 1–3 and the invariants table is **[Approved]**.

### 0.2 Identifiers

| Prefix | Meaning |
|---|---|
| `G-nn` / `NG-nn` | Goal / Non-goal |
| `INV-nn` | Invariant: a rule that must hold in every phase (section 4) |
| `OD-nn` | Open decision (section 21) |
| `R-nn` | Risk (section 20) |
| `AC-Pn-nn` | Acceptance criterion for phase *n* (section 19) |

Other documents (ADRs, task prompts, commit messages, test names) should cite these IDs instead of restating the rule.

### 0.3 Honesty rule for this document

This brief separates **what is decided**, **what is recommended**, and **what is unknown**. Numbers in this document are planning estimates unless a "Measured" label and a reference to a stored result accompany them. At the time of writing, nothing has been built, measured, deployed, or tested.

---

## 1. Product overview

### 1.1 What NetPulse is

NetPulse continuously measures a network connection from the user's own device, detects degradation, and explains in plain language what the measurements do and do not support.

It answers a familiar question: **"Why is my internet so slow?"**

Instead of showing one ping number, it combines several measurements to help separate:

- Local network or Wi-Fi problems
- Router or gateway problems
- DNS resolution failures
- ISP-side latency or packet loss
- Remote service or destination problems
- (Future, multi-vantage) regional connectivity degradation

### 1.2 Analogy and its limit

*Google Maps, but for your internet connection.* The analogy describes the user experience: a clear picture of conditions and delays. It is not a claim that NetPulse can always find the exact cause of a problem.

### 1.3 Who it is for [Proposed]

| Persona | Need | What they need from NetPulse |
|---|---|---|
| **Frustrated home user** | "Is it me, my router, or my ISP?" | A plain-language verdict with visible uncertainty and a next thing to check |
| **Technical or remote-work user** | Evidence for an ISP complaint; trend over weeks | Per-probe detail, history, exportable evidence |
| **The owner / engineer** | A real system to build, break, operate, and explain | Honest measurements, reproducible failure demos, documented decisions |

### 1.4 Example experience

A user notices slow pages and unstable video calls. NetPulse reports elevated latency, increased packet loss, normal DNS, and degradation across several destinations. It labels the result as a *possible* upstream problem, lists the measurements that support it, lists what is uncertain, and suggests what to investigate.

It must **not** blame an ISP because one probe timed out.

### 1.5 Why this project exists

NetPulse is also the owner's cloud-engineering learning and portfolio project. The goal is to build, deploy, operate, break, diagnose, and improve a real system, not to produce a repository that lists AWS service names. Section 19 turns this into concrete deliverables.

---

## 2. Goals, success criteria, and non-goals

### 2.1 Product goals

| ID | Goal |
|---|---|
| G-01 | Continuous network monitoring from the user's real connection |
| G-02 | Historical reliability measurements |
| G-03 | Latency, RTT-variation estimate, and packet-loss analysis |
| G-04 | DNS resolution monitoring |
| G-05 | TCP connectivity monitoring |
| G-06 | HTTP/HTTPS availability monitoring |
| G-07 | Gateway reachability where the platform supports it |
| G-08 | A dashboard that non-specialists can understand and technical users can drill into |
| G-09 | Device enrolment and authenticated telemetry ingestion |
| G-10 | Local buffering and retry that survive backend and network outages |
| G-11 | Explainable diagnostic summaries |
| G-12 | A foundation for multi-device and multi-region monitoring |

Regional reliability intelligence (correlating independent monitoring points) is a long-term capability, **not** an MVP guarantee.

### 2.2 Success criteria for the MVP [Proposed]

The MVP succeeds when all of these can be demonstrated and are backed by stored evidence (test output, a recorded run, a written report):

1. End-to-end flow works from a clean clone using documented steps.
2. The system survives the failure scenarios in section 17 without silent data loss.
3. The dashboard never shows missing data as success.
4. Every number or claim in the README links to a measurement or test.
5. The owner can explain each major design decision and its trade-offs without notes.

### 2.3 Non-goals

| ID | The MVP is not intended to |
|---|---|
| NG-01 | Replace enterprise network monitoring |
| NG-02 | Guarantee the exact cause of every outage |
| NG-03 | Confirm an ISP-wide or internet-wide outage from one device |
| NG-04 | Capture packet payloads or browsing history |
| NG-05 | Scan networks or probe arbitrary user-supplied IPs or URLs from AWS |
| NG-06 | Use machine learning to look "AI-powered" |
| NG-07 | Build microservices before a working product exists |
| NG-08 | Use AWS services without a concrete justification |
| NG-09 | Detect incidents or declare confirmed outages (explicitly deferred) |

---

## 3. Constraints and operating context

### 3.1 Budget and cloud access [Approved]

- Student project with a limited budget. The default spend is zero.
- No billable AWS resource may be created without explicit owner approval (INV-13).
- AWS credentials are not configured. Root access keys are never used.

### 3.2 Development environment

> **Owner to confirm.** The previous version of this brief said the initial development environment was *macOS on Apple Silicon*. The owner's current setup is a **Windows 11** laptop (Intel i5-1135G7, 8 GB RAM, 256 GB + 1 TB SSD) running Docker on **WSL2** with about **3.69 GiB** of memory available to Docker, repository at `D:\Projects\NetPulse`. This version of the brief assumes the Windows setup. If macOS is still in use, change this section and the matching section in `AGENTS.md` together.

Consequences of this environment [Proposed]:

| Constraint | Consequence |
|---|---|
| ~3.69 GiB Docker memory | The whole local stack (PostgreSQL, API, dashboard, simulated agents) must fit. Simulated agents run in **one process**, not one container each. Run the dashboard as a production build for benchmarks; the Next.js dev server is memory-hungry. |
| 8 GB host RAM | Do not run the full stack, a browser test run, and a load test at the same time. |
| Windows host, Linux containers | Probe behaviour (ICMP permissions, resolver behaviour, interface naming) differs between the host and containers. Real-network measurements must come from an agent running on the host, not in a container (see OD-01). |
| `D:\` bind mounts into WSL2 | Bind-mounted file watching and `node_modules` can be slow. Prefer named volumes for dependency directories. |

### 3.3 Cost guardrails [Proposed]

- Before any approved AWS provisioning: a budget alarm exists and the expected monthly cost has been written down using the AWS pricing calculator.
- Some AWS components (load balancers, managed databases, NAT gateways) charge by the hour whether or not they are used. Every provisioning proposal must state standing costs separately from usage costs and include a teardown plan.

---

## 4. Invariants

These rules hold in every phase. Tests, reviews, and ADRs should cite the ID. They are **[Approved]**.

| ID | Invariant |
|---|---|
| INV-01 | `device_id` is derived from authenticated credentials and server-side identity mapping. A client-supplied identity that does not match is rejected. The client never declares tenant ownership. |
| INV-02 | `observation_id` is generated at measurement time and is identical across retries. Ingestion is idempotent. Uniqueness includes the authenticated device identity. |
| INV-03 | Synthetic `not_observed` records are never uploaded. Missing observations are derived server-side from the expected schedule and configuration history. |
| INV-04 | Unacknowledged telemetry is never silently discarded. A batch is acknowledged only after durable persistence. Any loss (full spool, expired data) is reported explicitly. |
| INV-05 | `data_origin` is assigned by the server from trusted enrolment information. Simulated and real data are always distinguishable. |
| INV-06 | Summary statistics are computed server-side from submitted attempts. Client-provided aggregates are never authoritative. |
| INV-07 | Probe states are exactly `success`, `failure`, `unsupported`, `not_observed`. A timeout is a `failure`. Gateway health is a separate derived value and may be `unknown`. |
| INV-08 | Availability and coverage are separate metrics and are always presented together. |
| INV-09 | Diagnoses are hypotheses with stated confidence and limitations. One device or one timeout never supports an ISP-wide, regional, or internet-wide outage claim. |
| INV-10 | Configuration history keeps effective times. Historical coverage is never computed with the current configuration. |
| INV-11 | Probe destinations come from a predefined, operator-controlled set. The agent enforces its own destination policy. The backend cannot direct an agent to probe arbitrary addresses. No scanning. |
| INV-12 | No packet payload capture, no browsing history, minimal location data, no public exposure of individual users' IP addresses. |
| INV-13 | No paid or destructive infrastructure action without explicit owner approval. No root keys. Secrets never appear in the repository, logs, fixtures, or documentation. |
| INV-14 | No invented metrics, benchmarks, test results, users, deployments, or capabilities. Performance and scale claims require stored measurements. |
| INV-15 | The UI never shows missing, failed, or unsupported data as success, and never shows a derived diagnosis as a directly measured fact. |

---

## 5. Architecture

### 5.1 Initial architecture [Approved]

Monitoring Agent → HTTPS batch ingestion → FastAPI backend → PostgreSQL → Next.js dashboard

No message broker in the initial local architecture.

```mermaid
flowchart LR
  subgraph Device["User device and network (untrusted)"]
    P["Probe runner<br/>ICMP · DNS · TCP · HTTP · gateway"]
    S[("Durable local spool")]
    P --> S
  end
  S -- "HTTPS batches<br/>device credential" --> I
  subgraph Backend["NetPulse backend (trusted)"]
    I["Ingestion API (FastAPI)"] --> DB[("PostgreSQL")]
    DB --> C["Coverage and aggregation"]
    C --> D["Rule-based diagnostics"]
    DB --> Q["Dashboard API"]
    C --> Q
    D --> Q
  end
  Q --> UI["Next.js dashboard"]
```

### 5.2 Components and trust

| Component | Trust level | Responsibility |
|---|---|---|
| Monitoring agent | **Untrusted input source.** It runs on the user's machine and can be modified or impersonated. | Measure, spool, submit, enforce its own destination policy |
| Ingestion API | Trusted | Authenticate, validate, deduplicate, persist, acknowledge |
| PostgreSQL | Trusted | System of record |
| Coverage and aggregation | Trusted | Derive expected cycles, coverage, availability, rollups |
| Diagnostics engine | Trusted | Apply documented rules, attach evidence and confidence |
| Dashboard API / UI | Trusted (API), untrusted (browser) | Present results, never recompute authoritative values |

The backend is the authority for identity, data origin, derived statistics, and historical coverage.

### 5.3 Complexity rule

A component, service, dependency, or abstraction is added only when a documented requirement needs it. The ADR that adds it must answer: What requirement? What is the simpler alternative? What does it cost (money, memory, operations, learning)? How will it be tested and removed?

---

## 6. Monitoring agent

### 6.1 Technology [Approved]

Python with AsyncIO and bounded asynchronous probe execution. Libraries are chosen for platform compatibility, measurement reliability, permission needs, and maintainability, and recorded in an ADR.

### 6.2 Responsibilities [Approved]

- Execute scheduled probe cycles
- Record every attempt, outcome, timestamp, and duration
- Enforce bounded concurrency
- Never overlap cycles for the same probe
- Maintain a durable local spool
- Submit batches, retry failures, preserve unacknowledged observations
- Report local data loss explicitly
- Authenticate with device credentials

### 6.3 Platform support [Open → OD-01]

Do not assume Windows-only or universal support. Do not assume every probe works identically on every OS. If a probe needs extra permissions, drivers, or OS-specific dependencies, document them. A probe the agent cannot run is reported as `unsupported`, never as `failure` and never skipped silently.

### 6.4 Agent behaviours to define before coding [Proposed]

| Topic | Recommended behaviour |
|---|---|
| **Sleep and wake** | After sleep, resume on the next grid slot. No catch-up burst (already Approved). Missed slots stay missing and are derived server-side. |
| **Clock** | Durations use a monotonic clock. Timestamps use UTC. Wall-clock time is *device-reported* and untrusted; the server also records receive time (see section 8.5). |
| **DNS resolver policy** | Record which resolver answered. Probe both the system resolver and at least one explicitly configured resolver, otherwise "DNS is failing" cannot be separated from "my resolver is failing". |
| **Network context** | Record connection type (wired, Wi-Fi, other) and whether a VPN or captive portal is suspected. Do **not** collect SSIDs or BSSIDs by default. |
| **Address family** | State whether IPv4, IPv6, or both are probed. Record the family used per observation. |
| **Local policy engine** | The agent holds an embedded allowlist of destination IDs. It refuses any configuration that refers to a destination not in its allowlist (INV-11). |
| **Lifecycle** | Enrol with a one-time token, store the device credential in the OS credential store if available, support credential revocation. Packaging as a service and auto-update are out of scope until after Phase 2. |
| **Resource budget** | Set CPU and memory targets from measurement in an ADR. Do not promise numbers before measuring. |

---

## 7. Probe and measurement model

### 7.1 Probe categories [Approved]

| Probe | Purpose |
|---|---|
| ICMP | Reachability, round-trip time, packet loss |
| DNS | Name-resolution performance and failure |
| TCP | Connection establishment and reachability |
| HTTP/HTTPS | Application availability and response timing |
| Gateway | Local gateway reachability where supported |

### 7.2 Probe states [Approved — INV-07]

| State | Meaning |
|---|---|
| `success` | Executed and succeeded |
| `failure` | Executed and failed, including timeout |
| `unsupported` | Cannot be performed in this environment or configuration |
| `not_observed` | An expected measurement is missing from the history (server-derived only) |

A failed gateway probe is not a statement that the gateway is unhealthy. Gateway health is a derived assessment and may be `unknown`.

### 7.3 Scheduling

Approved starting point: one cycle every 30 seconds, about 10 ICMP echoes per burst, maximum burst deadline 15 seconds, no overlap, no catch-up bursts. The agent records the attempts actually performed. If the deadline expires early, unperformed attempts are represented as unperformed, never as lost packets.

Proposed additions:

- **Slot grid [Proposed].** Cycle slots are aligned to an interval grid anchored at the Unix epoch (slot = floor(time / interval)). This lets the server compute expected slots from configuration history alone, with no per-device phase information.
- **ICMP observation state [Proposed].** `success` if at least one reply was received, `failure` if the burst executed and received none. Packet loss is derived from the attempt list, not from the state.
- **Politeness.** At 10 echoes every 30 seconds, one destination receives 28,800 echoes per agent per day. That is fine for one device. A public fleet multiplies it onto third-party infrastructure, so revisit destination choice and rate before any public release (R-09).

### 7.4 RTT samples and variation estimate

Approved:

- Preserve RTT samples in send order
- Lost attempts are `null`
- The server computes statistics from submitted attempts
- Return `null` when a value cannot be computed meaningfully
- Never describe a simple within-burst variation estimate as a standards-compliant jitter measurement

Proposed definition (resolves OD-07):

> `rtt_variation_ms` = the mean of |RTT[i+1] − RTT[i]| over pairs of consecutive send-order attempts where **both** attempts received a reply. Pairs that include a lost attempt are skipped, not bridged. If fewer than one valid pair exists, the value is `null`.

Document it under that name and wording in the UI and API. Do not call it "jitter" without the qualifier.

---

## 8. Data contract

### 8.1 Identity [Approved — INV-01, INV-02, INV-05]

- `device_id` and tenant come from the credential, never from the payload.
- `observation_id` is generated at measurement time and kept on every retry.
- `data_origin` is assigned by the server.
- Unique constraint includes the authenticated device. If time partitioning is ever introduced, the partition key must be part of the unique constraint. Do not partition until a measurement shows it is needed, and document the resulting uniqueness design.

### 8.2 Configuration history [Approved — INV-10]

`configuration_version` is mandatory on every observation. The server stores each configuration with `effective_from` and `effective_to` so that the schedule that applied to any past slot can be reconstructed.

### 8.3 Example observation payload [Proposed]

Illustrative only. The final schema is decided in an ADR (OD-03). Notice what is **absent**: no `device_id`, no tenant, no `data_origin`, and no aggregate statistics.

```json
{
  "observation_id": "0190c2f4-7a1e-7c3b-9d52-3f1a6b8e2c10",
  "probe_type": "icmp",
  "destination_id": "dest-01",
  "configuration_version": 7,
  "cycle_slot_start": "2026-12-12T15:30:00Z",
  "started_at": "2026-12-12T15:30:00.412Z",
  "duration_ms": 9031,
  "state": "success",
  "address_family": "ipv4",
  "attempts_planned": 10,
  "attempts_performed": 10,
  "rtt_ms": [12.4, 11.9, null, 13.1, 12.2, 12.8, 12.0, null, 12.6, 12.3]
}
```

### 8.4 Batch ingestion semantics [Proposed]

| Case | Behaviour |
|---|---|
| New valid observation | Persist, report `accepted` |
| Same `observation_id` and same content | Report `duplicate` (a success for the client; stop retrying) |
| Same `observation_id` but different content | Report `conflict`, keep the first, log it. Never overwrite. |
| Invalid observation | Report `rejected` with a stable error code, marked non-retryable |
| Temporary server failure | Whole-request error marked retryable |
| Partially valid batch | Per-observation results. Valid ones are persisted; the response says exactly which were not. |
| Too old (OD-04) | Report `rejected: too_old` and count it in the agent's loss report |

Acknowledgement is returned only after a durable commit (INV-04). Set maximum batch size and payload size limits and document them.

### 8.5 Time handling [Proposed]

- All stored timestamps are UTC, timezone-aware.
- Each observation keeps the device-reported `started_at` and the server's `received_at`.
- Each batch includes the device's send time so the server can estimate clock skew.
- Observations whose skew exceeds a threshold are flagged, not silently corrected or dropped (OD-11).

### 8.6 Logical entities [Approved list, physical schema Open]

Users, tenants, devices, device credentials, device configurations, configuration history, probe definitions, destinations, observations, measurement attempts, aggregated reliability summaries. Add a data-loss report entity if OD-12 is accepted.

Indexes, constraints, partitioning, retention, and rollups are chosen from query requirements and measured workload (section 18), not guessed.

---

## 9. Coverage and availability

### 9.1 Principle [Approved]

A sleeping or offline agent cannot upload a record for a cycle it never ran. Therefore missing observations are **reconstructed on the server** from the schedule. Coverage runs from device enrolment to revocation and includes offline, sleeping, and non-reporting periods.

### 9.2 Definitions [Proposed]

For device *d*, probe *p*, window *W*:

```
expected(d,p,W)  = number of grid slots s in W such that
                     s >= enrolled_at(d) and s < revoked_at(d) (or now),
                     and the configuration effective at s schedules p,
                     and p is not declared unsupported for d at s     (OD-05)
received(d,p,W)  = number of those slots with at least one accepted observation
coverage         = received / expected                 (null if expected = 0)
availability     = success / (success + failure)       over executed observations
                                                       (null if none executed)
packet_loss      = lost attempts / attempts performed  (ICMP only; null if none)
```

### 9.3 Presentation rules

- Availability is never shown without coverage next to it (INV-08).
- High availability on low coverage is labelled **insufficient data**. The coverage threshold is set in an ADR rather than guessed here.
- A late observation can change past coverage and rollups, so derived values must be recomputable (section 10.4).

---

## 10. Local spool, retry, and ingestion

### 10.1 Spool sizing

Approved provisional starting limit: **500 MB per agent**. Estimated observation size: 0.5–1 KB (unmeasured planning assumption).

Planning arithmetic, showing the assumption that the original draft left implicit:

```
observations per cycle   = 5 destinations x 4 probe types = 20   (gateway adds ~1 more)
cycles per day           = 86,400 / 30 = 2,880
observations per day     = 20 x 2,880 = 57,600
500 MB at 1 KB each      = 500,000 observations ≈ 8.7 days
500 MB at 0.5 KB each    = 1,000,000 observations ≈ 17.4 days
```

These are unmeasured planning estimates, assuming decimal MB and 0.5–1 KB per observation. Actual storage usage and retention depend on serialization, metadata, filesystem overhead, and measurement. An ICMP observation carries ten RTT samples plus identifiers, so 0.5 KB may be optimistic. **Measure the real size** with the real serialization and storage engine, and record the result before relying on the "days of buffer" figure; 500 MB is not benchmark-validated.

### 10.2 Retry [Approved]

- Preserve unacknowledged observations
- Replay oldest first, with bounded retries, exponential backoff, and jitter
- Throttle replay so a recovering backend is not flooded
- Never change an `observation_id`
- Never discard silently

### 10.3 When the spool is full [Open → OD-13]

Recommendation: drop the **oldest** unacknowledged observations (the newest data is the most useful for the dashboard), and record a loss marker containing the count and time range lost. The agent reports this to the server at the next successful contact so that coverage shows a loss, not a mystery gap. Spool corruption detection and recovery must be tested (R-06).

### 10.4 Late observations

Approved: the late-data window is **at least seven days**, subject to validation. Late observations must be able to correct affected summaries and rollups. Policy for data older than the window: OD-04.

---

## 11. Backend

### 11.1 Technology [Approved]

Python, FastAPI, Pydantic, PostgreSQL. Migrations use a migration tool recorded in an ADR [Proposed: Alembic], run forward-only, and are reviewed before application.

### 11.2 Responsibilities [Approved]

Device authentication, tenant and ownership enforcement, batch ingestion, validation, idempotency and deduplication, durable persistence, configuration history, expected-schedule reconstruction, coverage calculation, historical aggregation, diagnostics, dashboard APIs.

### 11.3 API surface [Proposed]

| Endpoint | Purpose |
|---|---|
| `POST /v1/devices/enrol` | Exchange a one-time enrolment token for a device credential |
| `POST /v1/ingest/batches` | Submit a batch (device credential required) |
| `GET /v1/devices` | List the user's devices |
| `GET /v1/devices/{id}/summary` | Availability, coverage, and diagnostics for a window |
| `GET /v1/devices/{id}/series` | Time series by probe and resolution |
| `GET /v1/devices/{id}/observations` | Probe-level detail |
| `GET /healthz`, `GET /readyz` | Liveness and readiness |

Versioned from the start. Error responses use stable machine-readable codes.

### 11.4 Data management [Proposed]

Start with raw observations plus on-demand aggregation. Add precomputed rollups only if a measured query misses its target (OD-08). Retention proposal (OD-09): raw observations for 30 days, which matches the benchmark horizon, and rollups for longer. State the rationale and the storage arithmetic in the ADR.

---

## 12. Dashboard

### 12.1 Technology [Approved]

Next.js, React, TypeScript, Tailwind CSS.

### 12.2 Features [Approved]

Overall status, latency history, packet-loss history, RTT variation estimates, DNS performance, TCP and HTTP results, gateway reachability where supported, historical reliability, monitoring coverage, device status, probe-level detail, explainable diagnostics.

### 12.3 Rendering rules [Approved — INV-15]

Visualisations distinguish four things: successful, failed, unsupported, and missing. A derived diagnosis is visually and verbally distinct from a measured fact.

### 12.4 Additional requirements [Proposed]

- Every diagnostic card has an "Evidence" view: which measurements, which window, which destinations.
- Every chart has designed empty, loading, error, and low-coverage states.
- Colour is never the only carrier of meaning (accessibility). Text and patterns also distinguish states.
- Times are shown in the viewer's timezone with UTC available on hover.
- The UI never recomputes authoritative values; it displays what the API returns.

---

## 13. Explainable reliability intelligence

### 13.1 Approach [Approved]

Transparent statistical and rule-based reasoning. No machine learning in the MVP.

### 13.2 Rules [Proposed expansion of the Approved examples]

| Pattern | Hypothesis | Minimum evidence before it may be shown | Limits it must state |
|---|---|---|---|
| Gateway and external probes fail together | Possible local network, Wi-Fi, or router problem | Gateway probe supported; ≥ N consecutive affected cycles | Cannot separate Wi-Fi from router without more data |
| Gateway healthy, several external destinations degrade | Possible upstream (ISP or beyond) problem | ≥ 3 independent destinations affected; coverage above threshold | Does not prove an ISP fault |
| DNS fails while TCP to known IPs succeeds | Possible DNS resolution problem | DNS failures on both system and explicit resolver, or on one with the other healthy (which narrows the cause) | Resolver or domain-specific issues are possible |
| One destination fails, others healthy | Possible destination-specific problem | Other destinations healthy in the same cycles | Could also be a route to that destination |
| Several independent monitoring points agree | Possible regional or provider issue | Multi-vantage data (Phase 5 only) | Probe diversity and coverage must be accounted for |
| Not enough data | **Insufficient data** | Coverage below threshold or too few cycles | Says what is missing |

N and thresholds are set in the diagnostics ADR from observed data, not guessed in advance.

### 13.3 Confidence [Proposed]

| Level | Meaning |
|---|---|
| Low | Short window or a single signal |
| Medium | Consistent across enough cycles and destinations, with adequate coverage |
| High | Reserved for multi-vantage corroboration. **Never assigned in the single-device MVP.** |

### 13.4 Required output shape [Proposed]

Each diagnostic includes: hypothesis, confidence, supporting evidence, contradicting evidence, missing evidence, time window, and suggested user checks. A diagnostic may never say "confirmed", "caused by your ISP", or "ISP outage" on single-device evidence (INV-09).

---

## 14. Security and privacy

### 14.1 Authentication and tenancy [Approved]

Authenticated device identity, server-side tenant enforcement, secure credential handling, revocation, rate limits and quotas, validation of all telemetry. Amazon Cognito is a candidate for user authentication in a later AWS deployment. Local development authentication is OD-02.

### 14.2 Enrolment and credentials [Proposed]

- One-time enrolment token → device credential. The token expires and is single-use.
- The server stores only a hash of the credential.
- Credentials can be rotated and revoked. A revoked credential is rejected immediately.
- The credential is stored with OS-provided protection where available.

### 14.3 Cloud probe restrictions [Approved — INV-11]

Cloud probes target operator-controlled predefined destinations only. Any future custom-target feature requires strict input validation, egress restrictions, destination allowlists, rate limits, and abuse detection.

### 14.4 Privacy [Approved — INV-12]

No packet payloads. No browsing history. Minimal location. No public exposure of individual IPs. Aggregate regional information where appropriate. Explicit retention and deletion policies (OD-09).

### 14.5 Threat model summary [Proposed]

| Threat | Example | Mitigation |
|---|---|---|
| Device spoofing | Client claims another device's ID | INV-01: identity from credential only |
| Tenant crossing | Payload names another tenant | Tenant never read from payload; row-level checks in tests |
| Replay | Resubmitted old batch | Idempotency plus conflict detection |
| Poisoned data | Forged or absurd RTT values | Schema bounds, plausibility checks, `data_origin`, quarantine of rejected data |
| Resource abuse | Huge or very frequent batches | Size limits, per-device rate limits, quotas |
| SSRF or scanning via probes | Attacker tries to steer probes | INV-11: no remote-directed targets |
| Credential theft | Stolen device credential | Hashing, revocation, rotation, OS credential store |
| Secret leakage | Token in a log line | Redaction, log review, secret scanning in CI |
| Misleading results | Confident wrong diagnosis | INV-09, confidence ceilings, evidence view |

---

## 15. Cloud architecture and AWS roadmap

### 15.1 Candidate services [Approved as candidates only]

| Service | Potential responsibility |
|---|---|
| ECS Fargate | Containerised API and workers |
| Application Load Balancer | HTTP routing |
| RDS PostgreSQL | Managed database |
| S3 | Exports and object storage |
| SQS | Asynchronous processing where justified |
| Lambda | Lightweight event-driven processing |
| CloudWatch | Logs, metrics, alarms |
| ECR | Image storage |
| VPC | Network isolation |
| IAM | Identity and permissions |
| Secrets Manager | Application secrets |
| Cognito | User authentication |
| CloudFront | Frontend delivery where justified |
| Route 53 | DNS |

There is no requirement to use all of them.

### 15.2 Service admission test [Proposed]

Before any service enters the design, an ADR must state the requirement it serves, at least one cheaper or simpler alternative, standing monthly cost, security implications, and how it is removed. For OD-10, the comparison must include a minimal-cost option, not only the managed-services option.

### 15.3 Initial deployment direction [Approved]

Single region. A possible first deployment: ECS Fargate API, ALB, RDS PostgreSQL, S3 where appropriate, CloudWatch, ECR, VPC, IAM. SQS, Lambda, Cognito, CloudFront, and Route 53 only when a concrete requirement appears.

### 15.4 Explicitly deferred [Approved]

Kinesis Data Streams, AWS IoT Core, DynamoDB, and additional messaging infrastructure need a documented architectural reason. A broker is not required merely because the system handles telemetry.

### 15.5 Infrastructure as code [Approved]

Terraform: version-controlled, reproducible, reviewed plans, explicit cost awareness, least privilege, documented cleanup. Paid infrastructure is never provisioned without explicit approval. Generated Terraform is not a deployed environment.

---

## 16. Tooling, repository, and process

### 16.1 Tooling [Approved as a list; versions chosen at implementation]

| Area | Technology |
|---|---|
| Agent | Python, AsyncIO |
| Backend | Python, FastAPI, Pydantic |
| Frontend | Next.js, TypeScript, Tailwind CSS |
| Database | PostgreSQL |
| Containers | Docker |
| IaC | Terraform |
| CI/CD | GitHub Actions |
| Version control | Git, GitHub |
| Backend tests | Pytest |
| Frontend tests | Appropriate TypeScript/React tools |
| Browser tests | Playwright |
| Load tests | Locust |
| Observability | Structured local logs; CloudWatch in AWS |

Pin versions and record them. Do not install a dependency because it appears in this list.

### 16.2 Suggested repository layout [Proposed]

```
.
├── AGENTS.md
├── PROJECT_BRIEF.md
├── README.md
├── agent/              monitoring agent
├── backend/            FastAPI service
├── dashboard/          Next.js app
├── infra/              Terraform (no applies without approval)
├── tools/              simulator, fault injection, benchmark scripts
├── docs/
│   ├── adr/            Architecture Decision Records
│   ├── benchmarks/     stored measurement results
│   ├── fault-reports/  failure-injection results
│   ├── learning-log.md
│   └── runbooks/
└── .github/workflows/
```

### 16.3 Decision records [Proposed]

ADRs live in `docs/adr/NNNN-title.md` with status `Proposed`, `Accepted`, `Superseded`, or `Rejected`. Each cites the INV, OD, and R IDs it touches and lists alternatives, consequences, and how the decision will be verified. Only the owner marks an ADR `Accepted`. Template: `AGENTS.md`, appendix B.

---

## 17. Testing and failure engineering

### 17.1 Principle [Approved]

NetPulse is tested under failure, not only under ideal conditions. Faults are introduced deliberately and the results documented. No unauthorised scans or probes against third-party infrastructure.

### 17.2 Scenario matrix [Scenarios Approved; expected behaviour and evidence Proposed]

| Scenario | Expected behaviour | Evidence required |
|---|---|---|
| Internet connectivity disappears | Probes record `failure`; nothing is lost; spool grows | Spool count and recorded states |
| DNS resolution fails | DNS `failure`; TCP-to-IP probes unaffected; diagnostic matches the rule | Observation records and diagnostic output |
| Gateway unreachable | Gateway `failure`; gateway health derived, possibly `unknown` | Records and derived value |
| Remote destination down | One destination fails; others healthy | Per-destination records |
| Backend offline | Agent spools and retries with backoff | Accepted count equals produced count after recovery |
| Duplicate batch | No duplicate rows | Row counts before and after |
| Partially rejected batch | Valid rows persisted, invalid rows reported with codes | Per-observation response and database state |
| Agent restarts unexpectedly | No loss, no duplicate IDs | Spool and database comparison |
| Spool reaches capacity | Loss marker recorded and reported; coverage shows the gap | Loss report and dashboard |
| Spool file corrupted | Corruption detected, recoverable parts kept, loss reported | Recovery test output |
| Worker crashes mid-job | Job is retried or resumed safely | Logs and final state |
| Database connection interrupted | No acknowledgement without commit; client retries | Ingestion test |
| Credential revoked | Next request rejected immediately | Test result |
| Malformed telemetry | Rejected with a stable code; nothing persisted | Test result |
| Device claims another device's identity | Rejected | Security test |
| Configuration changes while data is buffered | Old data keeps its original `configuration_version`; coverage uses effective history | Coverage test |
| Clock jump or large skew | Flagged, not silently corrected | Test result |
| System sleep and resume | Gap stays missing; no catch-up burst | Test result |

### 17.3 Test layers [Proposed]

Unit tests for pure logic (jitter, coverage, rules). Integration tests with a real PostgreSQL. End-to-end tests with the agent, backend, and database. Browser tests with Playwright for rendering rules. Property-style tests for idempotency and coverage arithmetic. A test that passes only because of a mock of the thing being tested does not count as evidence.

### 17.4 Fault-injection write-ups

Each controlled fault run produces a short report in `docs/fault-reports/`: what was injected, what was expected, what happened, what was fixed. These are portfolio evidence (section 19).

---

## 18. Performance targets and benchmarking

### 18.1 Benchmark workload [Proposed, unverified]

```
10 agents x 5 destinations x 4 probe types x 2,880 cycles/day x 30 days
= 17,280,000 observation slots
```

This counts one observation per probe per cycle (an ICMP burst is one observation). The gateway probe is not destination-based and is excluded; it would add roughly 10 x 2,880 x 30 = 864,000 slots. **No such dataset has been generated, stored, or tested.**

### 18.2 Staged scale [Proposed]

Because the dev machine has 8 GB of RAM and about 3.69 GiB for Docker, run increasing sizes and stop where the hardware stops being representative: for example 1 million, then 5 million, then the full 17.28 million slots, recording the environment each time. A result from a laptop is reported as a laptop result.

### 18.3 What every benchmark must define [Approved]

The exact endpoint or query, dataset size, hardware and environment, database configuration, concurrent request count, cache state, measurement method, and success criteria.

The proposed target (a 30-day dashboard view in under two seconds) is **unverified** until measured and stored in `docs/benchmarks/`.

| Benchmark | Dataset | Environment | Result |
|---|---|---|---|
| *none run yet* | — | — | — |

Update this table only with real results.

---

## 19. Phases, exit gates, and learning

### Phase 0 — Engineering foundation (current)

**Deliverables:** repository structure; `PROJECT_BRIEF.md` and `AGENTS.md`; ADR index; draft ADRs for the open decisions that block Phase 1 (OD-01, OD-02, OD-03, OD-06, OD-07); initial CI skeleton; learning log started.

| ID | Exit gate |
|---|---|
| AC-P0-01 | Both documents agree with each other and with the real dev environment (section 3.2 resolved) |
| AC-P0-02 | OD-01, OD-02, OD-03, OD-06, OD-07 each have an ADR marked Accepted by the owner |
| AC-P0-03 | Repository skeleton exists and the empty project builds or lints in CI |

No application implementation in this phase.

### Phase 1 — Functional local MVP

**Suggested vertical slices [Proposed]:** (1) agent runs ICMP and DNS probes and prints results; (2) spool and replay with a fake backend; (3) ingestion and persistence with idempotency; (4) dashboard showing real data; (5) coverage; (6) diagnostics; (7) remaining probes, hardening, soak run.

| ID | Exit gate |
|---|---|
| AC-P1-01 | All four probe types plus gateway (where supported) run on the supported OS with bounded concurrency and no overlapping cycles, demonstrated by test |
| AC-P1-02 | Backend stopped for a test period, then restored: accepted count equals produced count, with no duplicates |
| AC-P1-03 | Agent killed mid-spool and restarted: no loss, no duplicate `observation_id` |
| AC-P1-04 | The same batch submitted three times leaves identical database state |
| AC-P1-05 | Forged `device_id`, tenant, and `data_origin` are rejected or ignored (tests) |
| AC-P1-06 | Dashboard shows success, failure, unsupported, and missing distinctly (browser test) |
| AC-P1-07 | Coverage derives correctly across an offline period and a configuration change (test) |
| AC-P1-08 | At least three diagnostic rules plus "insufficient data", each with evidence and limits |
| AC-P1-09 | A continuous soak run, with the duration set by ADR (suggested: at least 72 hours), with a written report |
| AC-P1-10 | The full stack runs inside the Docker memory limit |
| AC-P1-11 | README quick start succeeds from a clean clone, actually executed |
| AC-P1-12 | Tests pass in CI |

### Phase 2 — Reliability and multi-user foundations

Enrolment and revocation; tenant isolation; stronger ingestion resilience; historical coverage hardening; configuration history; recovery testing; observability; controlled load tests.
**Gate:** tenant-isolation tests pass; revocation takes effect immediately; every row of the section 17 matrix has a stored result.

### Phase 3 — AWS deployment

Containerise; Terraform; single-region environment; managed PostgreSQL; production authentication; HTTPS and secrets; CI/CD; monitoring and alarms; measured cost. **Provisioning requires explicit owner approval, a budget alarm, and a teardown plan.**
**Gate:** a reproducible deploy from code; a documented teardown that was actually tested; measured monthly cost recorded.

### Phase 4 — Advanced cloud engineering

Asynchronous processing and queue-based isolation where justified; worker scaling; failure recovery; database optimisation; ingestion load tests; cost optimisation; runbooks.
**Gate:** each added component has an accepted ADR and a measured reason.

### Phase 5 — Multi-region reliability intelligence

Multiple independent cloud monitoring points; regional comparison; correlation; better diagnostic confidence; regional visualisations. Regional outage assessment must account for probe diversity, coverage, destination behaviour, and measurement uncertainty.

### Learning and demonstration deliverables [Proposed]

The learning goal is met only if it leaves evidence. Per phase, the owner keeps:

| Artefact | Purpose |
|---|---|
| `docs/learning-log.md` | Short entries: what was built, what surprised me, what I can now explain |
| "Explain-back" questions | Two or three per milestone that the owner answers aloud or in writing without looking at code |
| Fault-injection reports | Evidence of failure engineering |
| Benchmark reports | Evidence of measured, not claimed, performance |
| Architecture diagram and ADR index | Evidence of reasoned design |
| Short demo script or recording | A repeatable demonstration, including a live failure |
| Cost report | Evidence of cost awareness |

Rule: nothing goes in the README, a portfolio page, or a CV bullet unless it is backed by one of these artefacts (INV-14).

---

## 20. Risk register [Proposed]

| ID | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| R-01 | ICMP needs elevated permissions or behaves differently per OS | High / Medium | Decide in OD-01; abstract the probe layer; report `unsupported` honestly |
| R-02 | Docker memory limit (~3.69 GiB) cannot hold the full stack | Medium / High | Single-process simulator; production build for benchmarks; measure with container stats before adding services |
| R-03 | Clock skew or jumps corrupt coverage | Medium / High | Monotonic durations, skew flags, server receive time (OD-11) |
| R-04 | Scope creep into AWS services or ML | High / High | Service admission test (15.2); phase gates; NG-06 to NG-08 |
| R-05 | Surprise AWS bill | Low / High | INV-13, budget alarm, teardown plan, no apply without approval |
| R-06 | Spool corruption or crash during write | Medium / High | Transactional spool storage, corruption tests in 17.2 |
| R-07 | Overconfident diagnostics erode trust | Medium / High | INV-09, confidence ceilings, evidence view, language review |
| R-08 | Database growth outpaces the laptop | Medium / Medium | Retention policy (OD-09), staged benchmarks, rollups only when measured |
| R-09 | Probing third-party destinations too aggressively at fleet scale | Low now / Medium later | Low rate, polite destinations, operator-controlled destination before public release |
| R-10 | Solo-developer bandwidth and an agent producing code the owner cannot explain | High / High | Learning log, explain-back questions, small reviewable slices, teaching notes in `AGENTS.md` |
| R-11 | Documents drift from reality | High / Medium | Docs-with-code rule in `AGENTS.md`; README states only verified facts |

---

## 21. Open decisions

Resolve through ADRs. Do not silently turn any of these into an implementation assumption. "Blocks" means the earliest phase work that must wait.

| ID | Question | Recommendation [Proposed] | Blocks |
|---|---|---|---|
| OD-01 | Which operating systems does the first agent officially support? | One first-class OS: the one the owner actually develops on. Put probes behind an interface. Report other platforms as `unsupported` until proven. Document permissions per probe. Run the agent on the host, not in a container, for real measurements. | P1 slice 1 |
| OD-02 | Local development authentication | Device: one-time enrolment token → bearer credential, hashed at rest. Dashboard: a single local dev user with a session, bound to `127.0.0.1`. Cognito later (Phase 3). | P1 slice 3 |
| OD-03 | Telemetry schema and indexing | ADR starting from the example in 8.3. Candidate index: `(device_id, probe_type, destination_id, cycle_slot_start)` plus a unique constraint on `(device_id, observation_id)`. Justify every additional index with a query. | P1 slice 3 |
| OD-04 | Treatment of data older than the late window | Reject as `too_old` and count it in the agent's loss report; never silently drop. | P1 slice 3 |
| OD-05 | How do `unsupported` probes affect coverage? | Exclude unsupported slots from `expected`, show them as a separate "unsupported" share, and require the agent to declare capability at enrolment and on configuration change. | P1 slice 5 |
| OD-06 | Initial predefined destinations | A small set chosen for provider diversity: several large public DNS resolvers (ICMP/TCP), a few stable HTTPS endpoints from different operators, and later an operator-controlled endpoint. Check each operator's acceptable-use terms. | P1 slice 1 |
| OD-07 | Variation estimate definition | The definition in 7.4, named `rtt_variation_ms`. | P1 slice 1 |
| OD-08 | Precompute vs on-demand | On-demand first. Add rollups (for example 5-minute and 1-hour) only where a measured query fails its target; design them to be recomputable after late data. | P1 slice 4 |
| OD-09 | Retention | Raw 30 days; rollups longer; deletion on account removal. Write the storage arithmetic in the ADR. | P1 hardening |
| OD-10 | Which AWS services does the first production deployment need? | Decide in Phase 3 via the admission test (15.2), comparing at least a managed and a minimal-cost option, with standing costs stated. | P3 |
| OD-11 | Clock skew policy | Record device and server times; flag skew above a threshold; do not rewrite timestamps silently. | P1 slice 2 |
| OD-12 | Data-loss report schema | A small record: count, time range, reason, reported at next successful contact. | P1 slice 2 |
| OD-13 | Spool-full policy | Drop oldest, record a loss marker (10.3). | P1 slice 2 |
| OD-14 | DNS resolver policy | Probe the system resolver and at least one explicit resolver; record which answered. | P1 slice 1 |
| OD-15 | Agent packaging and run mode (foreground, service, scheduled task) | Foreground process for the MVP; revisit in Phase 2. | P2 |
| OD-16 | IPv6 | State IPv4 or both explicitly; record the address family per observation. | P1 slice 1 |
| OD-17 | Tenancy in the MVP | Model tenants in the schema from the start; run with one tenant locally. | P1 slice 3 |

---

## 22. Glossary

| Term | Meaning |
|---|---|
| **Observation** | One probe's result for one cycle slot |
| **Attempt** | One packet or request inside an observation (an ICMP burst has several) |
| **Slot** | A scheduled time position on the interval grid |
| **Cycle** | The execution of all probes for a slot |
| **Coverage** | The share of expected slots with an accepted observation |
| **Availability** | The share of executed observations that succeeded |
| **Spool** | The agent's durable local queue of unacknowledged observations |
| **Rollup** | A precomputed aggregate over a time bucket |
| **Vantage point** | An independent place from which measurements are taken |
| **ADR** | Architecture Decision Record |

---

## 23. Change log

| Version | Date | Summary |
|---|---|---|
| 2.0 | 2026-12-12 | Added status tags and IDs; invariants table; environment section and Windows constraints; data contract and example; batch semantics; time handling; coverage formulas; expanded diagnostics rules with confidence; threat model; failure scenario matrix with evidence; staged benchmark plan; phase exit gates; learning deliverables; risk register; open decisions with recommendations; glossary. Spool arithmetic made explicit. All v1 requirements retained. |
| 1.0 | — | Initial brief. |

---

## Final product principle

**NetPulse must be trustworthy before it is impressive.**

A smaller system that measures accurately, preserves data, explains uncertainty, and recovers from failure is worth more than an elaborate architecture that only looks advanced. Build the product first. Add complexity when a requirement justifies it. Measure everything that matters.
