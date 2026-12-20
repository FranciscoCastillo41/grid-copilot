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
   grouping (a new alarm within `merge_gap_s` of a clear emits `reopened` on the same incident id instead
   of paging a new one), `hold_on_nan` (a second with no score holds the state instead of counting as
   below the line, so a dropped tag cannot clear an alarm) and suppression windows (maintenance: no
   incident opens; seconds inside a window reset the debounce; counted). A stream gap clears an open
   incident with reason `stream_gap`. If a restart finds a checkpoint written under a different model or
   params hash, the open incident is closed with reason `model_changed` and the new model starts clean, so
   no incident spans two models; the retire commits with a checkpoint for the new model, so a crash or a
   rolled-back config cannot resume the old engine with that incident open. A `reopened` incident is a new
   episode: an earlier acknowledgement no longer counts (it shows as `open` and is routed again), so an
   attack that resumes after an operator marked it a false alarm is never hidden. With `open_after_s=1, clear_ratio=1, clear_after_s=1,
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
   double-pages. Each route has its own worker, so a hung pager endpoint cannot delay tickets.
6. **API, contract `alerts_api.v1` (`contracts/alerts_api/openapi.json`, OpenAPI 3.1, version 1.0.0):**
   `net/http` (Go 1.22 routing): `GET /incidents`, `GET /incidents/{id}`, `POST /incidents/{id}/ack`,
   `GET /stream` (Server-Sent Events, resumable with `Last-Event-ID` from the log), `/healthz`, `/readyz`,
   `/openapi.json`, `/metrics`. The API is built to be read by an agent as well as the dashboard (the Phase 5
   copilot, which may be an MCP server over this API):
   - Every field in the spec has a description and a unit; every operation has an example.
   - Errors are RFC 9457 `application/problem+json` with a stable `code` from a closed enum in the spec
     (`invalid_cursor`, `invalid_body`, `incident_not_found`, `unauthorized`, `forbidden`, `store_error`, …),
     so a client branches on the code, never on prose. A repeated ack is not an error: 200 with the
     original acknowledgement.
   - `GET /incidents` filters by plant, status, severity and opened time, and pages with an opaque cursor
     (row-value keyset on the opened event's `(ts_ms, seq)`, unique and stable under inserts). `view=summary` returns a compact row
     (no evidence) sized for a model's context window.
   - Bearer tokens, stored only as sha256 in config, carry a scope: `read` (an agent can read and stream,
     never acknowledge) or `ack` (an operator console). With no tokens configured the service refuses to
     bind anything but loopback.
   - The served spec is byte-identical to the contract file (a test enforces it and that every route is
     documented).
   Ack only writes to this service's own log. No code path writes to a control system.
7. **Backpressure:** bounded channels between reader, scorer and store writer. `overflow: block` (replay: the
   reader slows, lag is reported) or `overflow: shed` (live: drop after `shed_after`, count
   `alerts_frames_shed_total`). Memory never grows without bound. Exactly-once in the log holds for
   `block`; under `shed` which frames are dropped depends on timing, so a replay after a crash can differ
   from the first pass (no duplicates, but not byte-identical). The store writer is fail-stop: a store
   error stops the pipeline and the process exits non-zero rather than scoring frames it cannot record.
8. **New Go dependencies:** `github.com/parquet-go/parquet-go` (read `sensor_frame.v1` Parquet; the
   standard library has no Parquet reader, and Apache `arrow-go` is far larger for read-only use),
   `modernc.org/sqlite` (pure Go keeps the single static binary; `mattn/go-sqlite3` needs cgo),
   `github.com/prometheus/client_golang` (the de facto `/metrics` exposition; hand-rolling histograms is a
   bug farm). Config is JSON (standard library) rather than YAML to avoid a fourth.
9. **Per-site calibration.** The Phase 3 final exam (PR 8, HAI 23.05, run `hai-23.05-exam-20261219T230608Z`)
   showed the frozen 21.03 PCA line does not transfer across releases: 13 of 52 attacks caught, 2.22 false
   alarms/day, eTaPR F1 0.221, against F1 0.743 on the 21.03 held-out splits. A real fleet will see the same
   thing across plants. So the champion is per plant: a plant may name its own `champion` (dataset version,
   scorer artifact, frozen params), each file pinned by its own sha256 and loaded and checked like the global
   one; plants without one use the global champion. Every event stamps its plant's model reference (artifact
   sha256, params sha256, frozen run id, k, anchor) and line, and `/readyz` lists the model per plant.
   Changing a plant's calibration retires its open incident with `model_changed`. The calibration procedure
   itself (fit the scorer on the site's normal history, choose k on its validation window, freeze) is a
   follow-up; this decision only makes the service ready to serve its output.

`alert.v1` and `alerts_api.v1` are new in this ADR and have not been released before it merges, so the
additions made while it was in review (`reopened`, `model_changed`, the API contract) ship as 1.0.0. Any
change after merge follows `contracts/README.md` (bump, ADR, every consumer).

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
Parity on the full HAI 21.03 test files needs the exporter wired to `fit_pipeline` (merged with PR 6: the train
tail with the purge gap); that is a follow-up, and until then parity is proven on the committed fixture.

**Verification:** Fixture parity test (Go scores within 1e-9 of Python, identical alarm runs and incidents in
parity mode); table-driven and fuzz tests of the engine's invariants; a chaos test that SIGKILLs the binary
mid-stream repeatedly and compares the final log with an uninterrupted run (no lost, no duplicate events);
a load test of 100 plants reporting p99 sensor-to-visible latency against the 2 s budget, results in
`serve/BENCHMARKS.md`; `go test -race`; API tests for problem codes, scopes, pagination and the spec;
a two-plant test where each plant's events carry its own champion's pins and line.
