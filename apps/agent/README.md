# NetPulse Agent

This package provides the cross-platform probe engine and a foreground recurring runtime for configured ICMP, DNS, TCP, and HTTP/HTTPS checks. It does not spool results, enroll devices, or upload telemetry. Each result is an internal measurement object; it is not a finalized API payload.

The supported probe status values are `success`, `failure`, and `unsupported`. `not_observed` is represented in the shared status vocabulary for interpretation only; result validation rejects it because missing observations are derived by the server (INV-03, INV-07). Result timestamps are timezone-aware UTC. Durations use a monotonic clock. No device, tenant, or data-origin identity is accepted or emitted.

## Platform behavior

| Platform | ICMP implementation | Notes |
|---|---|---|
| macOS | `ping -n -c 1 -W <milliseconds>` subprocess | Uses `LC_ALL=C`; the process is killed on timeout or cancellation. Install/use the OS `ping` utility. |
| Linux | `ping -n -c 1 -W <seconds>` subprocess | Uses `LC_ALL=C`; availability and permissions depend on the distribution's ping binary/capabilities. |
| Windows 11 | Windows IP Helper `IcmpSendEcho` via `ctypes` | IPv4 targets; does not require running the whole agent elevated. OS policy can still deny ICMP. The API call has a bounded OS timeout; a worker thread may finish shortly after caller cancellation. At most four ICMP worker calls are outstanding. |

The `icmp_adapter_available` capability field reports whether an adapter/tool is present; it cannot guarantee that the host policy permits a real echo. A permission-denied attempt returns `unsupported`. ICMP is never replaced by TCP or another measurement. It records actual attempts in send order, null RTT for loss, and whether the 15-second burst deadline prevented completion. A burst with one or more replies is `success`; otherwise it is `failure`. Packet loss is reported separately from burst success. RTT samples are not RFC 3393 IPDV.

DNS, TCP, and HTTP hostname lookups share a dedicated four-thread operating-system resolver pool. A timeout or cancellation stops awaiting the result but cannot safely terminate an OS resolver call already running. Its worker slot remains occupied until that call returns, so at most four resolver calls can be outstanding; further requests fail with `resolver_busy` instead of accumulating without bound. The pool does not block asyncio's default executor shutdown, but Python may wait for its worker threads during interpreter shutdown if an OS resolver call never returns. TCP connects to resolved addresses with its configured total timeout. HTTP uses asynchronous sockets, a `HEAD` request, one total bounded timeout, standard TLS certificate verification, and no automatic redirects. A 3xx response is recorded as an HTTP response and flagged as not followed. It does not collect response headers or bodies, credentials, or cookies. Targets come only from an operator-maintained TOML file; CLI arguments cannot supply a destination. Only configure destinations the operator controls or is authorized to measure (INV-11).

## Install

Python 3.13 is the supported version for all three platforms. `uv.lock` pins development and runtime dependency resolution. Runtime probes use the Python standard library; pytest, pytest-asyncio, and Ruff are development-only.

### macOS (zsh)

```sh
cd apps/agent
uv python install 3.13
uv sync --locked --all-extras
uv run netpulse-agent capabilities
```

### Windows 11 (PowerShell)

```powershell
Set-Location apps/agent
uv python install 3.13
uv sync --locked --all-extras
uv run netpulse-agent capabilities
```

### Linux (bash)

```bash
cd apps/agent
uv python install 3.13
uv sync --locked --all-extras
uv run netpulse-agent capabilities
```

Install the official `uv` package manager using the installation method approved for your machine. No virtual environment, administrator shell, container, or global Python package installation is required; `uv` creates the package-local environment.

## Run a one-shot cycle

Review `examples/targets.toml`, then run:

```sh
uv run netpulse-agent list-probes
uv run netpulse-agent run --config examples/targets.toml
```

The example targets use loopback only. Replace them only with operator-approved configured destinations. The command prints a JSON array in configuration order. Each observation gets a UUID when its result is created. No arbitrary target flags are provided.

## Run recurring monitoring

Start the foreground runtime from `apps/agent` with the same operator-maintained target file:

```sh
uv run netpulse-agent monitor --config examples/targets.toml
```

The first cycle starts immediately. Later cycles use a 30-second monotonic interval phased from that process start; they are not aligned to UTC or the Unix epoch. If a cycle runs past one or more due times, those slots are skipped and the next cycle waits for the next future interval. Cycles run sequentially, so this runtime cannot overlap its own cycles and never launches catch-up work. Restarting the process starts a new interval phase. The server-side expected-slot alignment remains a separate design question; the proposed epoch-aligned grid in the brief has not been accepted.

The runtime writes JSON Lines lifecycle and cycle summaries to stderr. Individual measurement results remain in process memory for the cycle and are not persisted or uploaded; durable local storage is a later phase. Individual probe failures are counted and do not stop later cycles. Unexpected cycle exceptions include structured traceback locations, while exception messages and source lines are omitted.

Stop with **Ctrl+C** (SIGINT) on macOS, Windows, or Linux, or send SIGTERM on systems that support it. Windows also handles Ctrl+Break (SIGBREAK) when available. Signal-driven and programmatic shutdown share one cleanup operation: it cancels active probe work and waits up to the configured five-second limit, then restores prior signal handlers. If cycle cleanup exceeds that limit, the runtime reports a shutdown failure, remains in `stopping`, and the CLI exits nonzero when the event loop can close. Python cannot forcibly terminate a cancellation-resistant coroutine or native worker; an outstanding task may therefore delay interpreter shutdown. The current implementation runs as a foreground process; it does not install an OS service or survive machine sleep/restart.

## Checks

Run on macOS/Linux (bash or zsh) or Windows (PowerShell), from `apps/agent`:

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

The automated unit suite mocks OS adapters and uses only loopback DNS/socket/HTTP fixtures; it does not require public internet. GitHub Actions runs the same checks on Ubuntu, macOS, and Windows with Python 3.13. That CI matrix is automated platform coverage, not proof that all supported systems have been manually exercised. Real ICMP availability depends on the runner/host and is not required by ordinary unit tests.

## Design and learning note

The probe contract is platform independent; only ICMP reaches into OS-specific facilities. Asyncio gives DNS/TCP/HTTP bounded waiting and lets the cycle cap concurrent work. The simpler alternative—calling shell `ping` on every platform—was rejected because flags, output, and localization vary; Windows uses the OS ICMP API instead. To troubleshoot, inspect `capabilities`, then the per-result `status` and `error_class`; do not interpret DNS failure as proof the internet is down.

Explain back: Why does a successful ICMP burst not imply zero packet loss? Why can `not_observed` not be emitted by the agent? Why does a timeout result use elapsed monotonic time rather than wall-clock subtraction?
