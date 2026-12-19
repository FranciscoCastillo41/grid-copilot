# 0011 · Phase 4 alert service: PCA scored in Go, incident engine, SQLite audit log, outbox routing

**Status:** Accepted (2026-12-19, accepted as proposed under the project's standing rule)

**Context:** Phase 3 (ADR 0009, PR 6) froze a champion: the PCA detector alone, alarming when its 10 s
smoothed score is above `k × anchor`, where `anchor` is the detector's stable 1-false-alarm/day threshold on
the attack-free train tail and `k = 0.7937…` is read from `evals/frozen/hai-21.03.json` (params sha256
`45030e1a…`). The hybrid with the CNN did not beat it. Phase 4 turns that score into operational alarms: an
operator should be paged once per real incident, never twice, and an auditor should be able to see which
model and threshold produced every alarm. The serving standard (`04-serving.md`) sketches a Rust `infer`
service (ONNX) feeding a Go `alerts` service over gRPC `score.v1`. (Numbered 0011: PR 6 holds 0009 and PR 7
holds 0010.)

**Decision:**
1. **One Go service, `serve/alerts`, scores PCA in-process.** PCA scoring is one normalisation, two small
   matrix products and a max per second (≈ 80 tags × ≈ 30 components), microseconds in plain Go. A separate
   Rust/ONNX `infer` hop would add a network call, a second process to keep alive and a protobuf contract
   for no accuracy or latency gain. `serve/infer` and `score.v1` are deferred until a neural champion needs
   them; the scorer sits behind a `Scorer` interface so that swap is local.
2. **New contract `pca_scorer.v1`** (`contracts/pca_scorer/`, JSON + JSON Schema, version 1.0.0): the input
   tag order, the tags used, normaliser mean/std, PCA mean and components, per-tag residual scale, smoothing
   window, anchor threshold and provenance (dataset version, config hash, git SHA, train manifests).
   Producer: `model/` (`grid_model.export`). Consumer: `serve/alerts`. Golden fixture: a PCA fitted on the
   committed 600 s `train1` fixture, plus the Python reference scores and alarms on the `test1` fixture. The
   service refuses an artifact or frozen-params file whose sha256 differs from its config, and refuses a
   frozen rule it cannot serve (anything but `single`/`pca`), rather than silently serving something else.
   The frozen file's params sha256 is recomputed in Go exactly as Python computes it, and stamped on every
   incident with the artifact sha256 and the alarm line.
3. **Incident engine:** a pure, clock-free state machine per plant (`normal → suspect → alarm → cleared`,
   acknowledgement recorded separately), driven only by frame timestamps. Debounce (`open_after_s` seconds
   above the line), hysteresis (clear only after `clear_after_s` seconds below `clear_ratio × line`),
   grouping (a new alarm within `merge_gap_s` of a clear re-opens the same incident) and suppression windows
   (maintenance: no incident opens; counted). With `open_after_s=1, clear_ratio=1, clear_after_s=1,
   merge_gap_s=0` it reproduces Phase 3's alarm runs exactly: that is the parity mode. A gap in the stream
   (step ≠ 1 s) resets the smoother, as Phase 3's tracks do.
4. **Store: SQLite (`modernc.org/sqlite`, pure Go, no cgo)**, one append-only `incident_events` table
   (unique on incident, kind, time), a `checkpoints` table and an `outbox` table. Events, outbox rows and
   the plant's checkpoint (last frame, engine and smoother state) commit in one transaction. Incident ids are
   deterministic (plant, start time, model hash), so a replay after a crash regenerates the same ids and the
   unique key drops them: at-least-once in, exactly-once in the log.
5. **Routing via the outbox:** severity rules map an incident to routes (`dashboard`, `pager` webhook,
   `ticket` webhook). Each delivery carries `Idempotency-Key: <incident>:<kind>:<route>`; retries use
   exponential backoff with jitter, a per-call timeout and a cap, and a delivery is marked done only after a
   2xx. A crash between send and mark resends with the same key, so a receiver that honours the key never
   double-pages.
6. **API:** `net/http` (Go 1.22 routing): `GET /incidents`, `GET /incidents/{id}`, `POST /incidents/{id}/ack`,
   `GET /stream` (Server-Sent Events, resumable with `Last-Event-ID` from the log), `/healthz`, `/readyz`,
   `/metrics`. Ack only writes to this service's own log. No code path writes to a control system.
7. **Backpressure:** bounded channels between reader, scorer and store writer. `overflow: block` (replay: the
   reader slows, lag is reported) or `overflow: shed` (live: drop after `shed_after`, count
   `alerts_frames_shed_total`). Memory never grows without bound.
8. **New Go dependencies:** `github.com/parquet-go/parquet-go` (read `sensor_frame.v1` Parquet; the
   standard library has no Parquet reader, and Apache `arrow-go` is far larger for read-only use),
   `modernc.org/sqlite` (pure Go keeps the single static binary; `mattn/go-sqlite3` needs cgo),
   `github.com/prometheus/client_golang` (the de facto `/metrics` exposition; hand-rolling histograms is a
   bug farm). Config is JSON (standard library) rather than YAML to avoid a fourth.

**Alternatives considered:**
- *Rust `infer` + gRPC as in the standard:* right for an ONNX CNN, overhead for PCA. Deferred, not dropped.
- *Postgres:* better for many writers and remote readers; one plant box with one writer does not need a
  server. The store is behind an interface; Postgres is a second implementation when a fleet needs it.
- *Kafka/NATS between stages:* durable queues would replace the checkpoint table, at the cost of a broker on
  every edge box. Channels plus a transactional checkpoint give the same guarantee in one binary.
- *OpenTelemetry metrics SDK:* the cross-cutting standard names OpenTelemetry. Prometheus client first,
  because that is what a plant's existing Grafana scrapes; OTel traces with the frame `trace_id` are a
  follow-up (logged as a gap in the README).

**Consequences:** The service is one ~20 MB static binary with no runtime. Serving the CNN later needs
`serve/infer` and `score.v1`; the `Scorer` interface is where it plugs in. `pca_scorer.v1` is a second
artifact format next to the planned ONNX `model_artifact.v1`; for linear models that is simpler than ONNX
and keeps exact numerical parity. SQLite limits the store to one writer process, which is the design.
Parity on the full HAI 21.03 test files needs PR 6's `fit_pipeline` (the train tail with the purge gap), so
the exporter CLI is wired to it once PR 6 merges; until then parity is proven on the committed fixture.

**Verification:** Fixture parity test (Go scores within 1e-9 of Python, identical alarm runs and incidents in
parity mode); table-driven and fuzz tests of the engine's invariants; a chaos test that SIGKILLs the binary
mid-stream repeatedly and compares the final log with an uninterrupted run (no lost, no duplicate events);
a load test of 100 plants reporting p99 sensor-to-visible latency against the 2 s budget, results in
`serve/BENCHMARKS.md`; `go test -race`.
