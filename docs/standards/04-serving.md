# 04 · Serving (Rust + Go) — `serve/`

**Goal:** run the model on a live stream behind a fast, observable API and turn scores into deduplicated, actionable alerts.

## Architecture

```
hai-replay (stream) ──► infer (Rust, gRPC) ──score.v1──► alerts (Go) ──alert.v1──► copilot / dashboard
                                                          │
                                                          └── store (SQLite/Postgres): alerts, acks
```

- **`serve/infer` (Rust):** loads the ONNX model (`ort` crate) and normaliser from the model card; keeps a ring buffer per stream; scores each window. gRPC (`tonic`) for streaming, plus `/healthz`, `/readyz`, `/metrics`.
- **`serve/alerts` (Go):** consumes scores, applies threshold + hysteresis + minimum duration, deduplicates into incidents, persists, and exposes an HTTP/JSON + SSE (or WebSocket) API for the dashboard and copilot. Ack/resolve endpoints for operators.
- Protobuf definitions in `contracts/proto/`, linted with `buf`, generated code not hand-edited.

## Performance budgets (measured, in `serve/BENCHMARKS.md`)

| Metric | Budget |
|---|---|
| infer p99 per window, CPU, batch 1 | ≤ 10 ms |
| infer throughput, 8 cores | ≥ 5,000 windows/s |
| End-to-end sample → alert visible in API | ≤ 2 s p99 |
| infer RSS steady state | ≤ 300 MB |
| alerts RSS at 1,000 open incidents | ≤ 150 MB |
| Cold start to ready | ≤ 5 s |

Load tests with `ghz` (gRPC) and `k6` or `vegeta` (HTTP), committed scripts, results with machine details. Profile with `pprof` (Go) and `cargo flamegraph` before any optimisation PR.

## Reliability standards

- Bounded queues everywhere; when full, shed load explicitly and count it (metric + log), never block forever or grow without bound.
- Timeouts and deadlines on every call; retries only with backoff + jitter and only for idempotent calls.
- Graceful shutdown: stop accepting, drain in-flight, flush state, exit within 10 s.
- Alerts are idempotent (incident key = stream + tag set + start window) so replays never double-alert.
- Model hot-swap behind a version check: the new model must pass the serving parity suite before going live; rollback is one config change.
- Containers: multi-stage builds, distroless/minimal base, non-root, read-only filesystem, health checks. `docker compose up` runs the whole stack locally.

## Testing

- Parity: Python reference scores vs `infer` on the fixture, max abs diff ≤ 1e-5; identical alert sets.
- Alert logic: table-driven tests for threshold, hysteresis, duration, dedup, flapping.
- Integration: compose stack + `hai-replay` of an attack fixture produces the expected incidents.
- Chaos-lite: kill `infer` mid-stream; `alerts` reports degraded health and recovers without duplicates.

## Non-negotiables

- No write path to any control system. The services only read streams and write alerts.
- Same windowing/normalisation as training, proven by the parity test.
- Every endpoint has RED metrics and traces with the sample's `trace_id`.

## Definition of Done

- [ ] Stack runs with `docker compose up` from a clean clone
- [ ] Every budget in the table measured and met (or ADR explaining the miss)
- [ ] Parity suite green; alert logic tests green; integration test green
- [ ] Load-shed, timeout and graceful-shutdown behaviour tested
- [ ] Threat model table in each service README
- [ ] Grafana (or similar) dashboard JSON for RED metrics committed
