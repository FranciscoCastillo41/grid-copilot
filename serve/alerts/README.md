# `serve/alerts`: the Phase 4 alert service (Go)

Turns a frozen detector's score into operational alarms: the control checks of ADR 0029, or the Phase 3 PCA. Each alarm is debounced, grouped,
suppressed during maintenance, auditable and delivered once. The design and its trade-offs are in
[ADR 0011](../../docs/adr/0011-phase4-alert-service.md) and [ADR 0030](../../docs/adr/0030-serve-the-control-checks.md).

```
source (Parquet replay | synthetic | later: OPC UA, MQTT, historian)
  └─► frames, bounded ─► control checks or PCA ─► incident engine           one goroutine pair per plant
                                                        └─► commits, bounded ─► store writer (SQLite, 1 tx/batch)
                                                                                   ├─► SSE hub ─► dashboard, copilot
                                                                                   └─► outbox ─► router ─► pager / ticket webhooks
```

## What it guarantees

- **Same answers as offline.** The checks are scored in-process from a `check_scorer.v1` artifact and alarm by the rule
  they were tested with (`evals/frozen/hai-checks.json`: the line and the hold), whatever the engine knobs below say. An alarm
  names the check that failed, its loop, the reading and what it should have been. The PCA is scored in-process from a `pca_scorer.v1` artifact, with the alarm
  line `k × anchor` taken from Phase 3's frozen params file. Both files are pinned by sha256 in the config, and
  the service refuses to start on a mismatch. In parity mode the incidents equal Phase 3's alarm runs
  exactly (`internal/parity`, `alerts parity`).
- **Operator-grade incidents.** The incident engine has five knobs:
  - `open_after_s` (debounce): seconds above the line before an incident opens.
  - `clear_ratio` and `clear_after_s` (hysteresis and grouping): the incident clears only after
    `clear_after_s` seconds at or below `clear_ratio × line`, so flags close together become one incident.
  - `high_ratio`: severity escalates once the peak reaches `high_ratio × line`.
  - `merge_gap_s` (grouping across clears): a new alarm within this many seconds of a clear emits `reopened`
    on the same incident id instead of paging a new one. A reopened incident needs a new acknowledgement and
    is routed again (routes default to `opened`, `reopened` and `escalated`).
  - `hold_on_nan`: a second with no score holds the current state, so a dropped tag can neither clear an alarm nor,
    unless it lasts longer than `open_after_s`, restart the count towards one.
  - Per-plant maintenance windows: nothing opens inside them, and suppressed seconds are counted.
  - A gap in the 1 Hz stream closes an open incident (`stream_gap`). A restart under a different model or
    params hash closes it with `model_changed`, so no incident spans two models.
- **Per-site calibration.** A plant can name its own `champion` (dataset version, scorer artifact, frozen
  params, each pinned by sha256); others use the global one. Events carry their plant's model reference and
  line, and `/readyz` lists the model per plant. Motivation: the frozen HAI 21.03 line did not transfer to HAI
  23.05 in the Phase 3 final exam (run `hai-23.05-exam-20261219T230608Z`, PR 8: 13 of 52 attacks caught, 2.22
  false alarms/day, eTaPR F1 0.221). The procedure that produces a site calibration is a follow-up.
- **Audit trail.** Every event goes to the append-only `incident_events` table (triggers refuse UPDATE and
  DELETE). Each event carries the model artifact sha256, the Phase 3 params sha256
  (`45030e1a…` for HAI 21.03), the frozen run id, `k`, the anchor, the line, a score history and the top
  contributing tags.
- **Crash safety: at-least-once in, exactly-once in the log.**
  - Events, their outbox rows and the plant's checkpoint (last frame, engine and smoother state) commit in one
    transaction.
  - On restart, each plant resumes after its checkpoint.
  - Incident ids are deterministic, and the log is unique on (incident, kind, ts), so replayed frames add
    nothing.
- **Delivery without double pages.** Webhooks carry `Idempotency-Key: incident:kind:ts:route`. Only a 2xx counts as
  delivered; a redirect does not. Failed
  deliveries retry with exponential backoff, jitter, a timeout and a maximum number of attempts. A crash
  between send and mark resends with the same key. Each route has its own worker, so a hung pager cannot
  hold up tickets.
- **Fail-stop on store errors.** If the store cannot commit, the pipeline stops and the process exits
  non-zero instead of scoring frames it cannot record; compose restarts it. A plant whose source or checkpoint fails
  is logged and turns `/readyz` to 503, while the others stay monitored.
- **Bounded memory.** Every queue between stages is bounded:
  - With `overflow=block` (replay), the source waits and lag is reported.
  - With `overflow=shed` (live), a frame is dropped after `shed_after` and counted. Which frames drop depends on
    timing, so exactly-once in the log is only guaranteed with `block`.
  - Each plant keeps at most `history_s` seconds of readings for charts, about 1.2 MB per hour. At the default 4 h, 14 plants
    fit in 150 MB with the image's `GOGC=30`; lower it for more.
  - A stream client that takes nothing for 5 s is disconnected and resumes from `Last-Event-ID`.
- **Advisory only.** The service reads streams and writes its own database and webhooks. No code path writes
  to a control system.

## Run

```bash
cd serve/alerts && go build -o ../../bin/alerts ./cmd/alerts && cd ../..
bin/alerts serve -config serve/alerts/configs/fixture.json     # HAI test1 fixture at 100x + one synthetic plant
curl -s localhost:8080/incidents | jq
curl -N localhost:8080/stream                                   # live events (SSE)
curl -s -X POST localhost:8080/incidents/<id>/ack -d '{"operator":"me","verdict":"real"}'
just alerts-token && docker compose up                          # same stack, distroless non-root image, 127.0.0.1 only
curl -s -H "Authorization: Bearer <token>" localhost:8080/incidents   # compose's API needs the printed token
```

Serve the real HAI model and check it against Python on full data (needs `just fetch-hai` and `just ingest`):

```bash
just checks-parity                       # HAI 21.03: export the control checks, replay test5, compare with Python
just alerts artifacts/serving/hai-21.03-checks-alerts.json
just alerts-parity                       # HAI 21.03: export the PCA from fit_pipeline, replay test2, compare
just alerts artifacts/serving/hai-21.03-alerts.json
```

`grid-model export-pca` fits exactly what Phase 3 evaluated (train splits only, train tail split off by time
with the purge gap), and its anchor equals Phase 3's PCA anchor. On HAI 21.03 every test file matches: 402,005
seconds, max relative score difference 1.5e-11, 68 of 68 alarm runs identical
([`serve/PARITY.md`](../PARITY.md) has the hashes, commit and per-split results).

Changing a plant's detector on an existing store closes its open incident and carries on after the last second scored:
older data is not scored again.

## API (`alerts_api.v1`)

The contract is [`contracts/alerts_api/openapi.json`](../../contracts/alerts_api/openapi.json) (OpenAPI 3.1,
served at `/openapi.json`). It is written for agents as well as the dashboard: every field has a description
and unit, every operation an example, and errors are RFC 9457 `application/problem+json` with a stable `code`.

| Endpoint | What |
|---|---|
| `GET /incidents?plant=&status=&severity=&opened_since_ms=&opened_until_ms=&limit=&cursor=&view=summary` | Most recently opened first; cursor pages; `view=summary` is a compact row without evidence |
| `GET /incidents/{id}` | Incident with its full event history |
| `POST /incidents/{id}/ack` `{operator, note?, verdict?: real\|false_alarm\|unsure}` | 201 first time; 200 with the original on repeat |
| `POST /incidents/{id}/verdict` `{operator, verdict, note?}` | Revise the verdict (the latest wins; all stay in the log); 200 if unchanged |
| `POST /incidents/{id}/resolve` `{operator, note?, verdict?}` | Close a cleared incident in this system (also acknowledges); 409 `incident_active` while it is still in alarm; 200 with the original on repeat |
| `POST /incidents/{id}/explanations` `{explanation: {schema, ...}}` | The copilot's explanation, stored as sent (scope `annotate`, at most 32 KiB); 200 with the original for an identical repeat; at most 20 per episode (409 `explanation_limit`) |
| `GET /plants` | Each plant's state, last frame and its age in seconds, frame counts, open incident, model, line and time zone |
| `GET /plants/{id}/tags` | Each input tag: process, used by the model, normal band, and from `tag_dictionary` its description, unit and range |
| `GET /plants/{id}/history?tags=&from_ts_ms=&to_ts_ms=&max_points=` | Recent readings for charts: the score and up to 16 tags, lowest and highest per step, null where nothing arrived. From memory (`history_s`, 4 h by default), so empty after a restart (ADR 0024) |
| `GET /stream` | SSE of `alert.v1` events; `id:` is the log seq; resumes from `Last-Event-ID` or `?after=` |
| `GET /healthz`, `GET /readyz` | Liveness; readiness (store reachable, every plant running or done, model per plant) |
| `GET /openapi.json` | The contract above |
| `GET /metrics` | Prometheus |

Auth: bearer tokens in config, stored only as sha256, each with a scope. Every scope can list, fetch and stream.
`ack` (an operator console) can also acknowledge, give verdicts and resolve. `annotate` (the Phase 5 copilot) can
also attach explanations and nothing else; `ack` cannot attach explanations. Every API event records the token's
name as `client`. With no tokens the service refuses a non-loopback `http_addr`. `/healthz`, `/readyz`,
`/openapi.json` and `/metrics` stay open for probes, scrapers and clients that need the spec before they have a
token.

Every event carries a `trace_id` (stable across replays); webhooks send it as a W3C `traceparent` header (ADR
0018). Alert evidence gives each top tag's raw reading and its normal band, so an explanation can quote numbers
without the raw data.

## Metrics

| Metric | Meaning |
|---|---|
| `alerts_frames_total`, `_shed_total`, `_duplicate_total`, `_future_total`, `_unscored_total` | Frame flow by plant |
| `alerts_source_lag_seconds` | Backpressure |
| `alerts_score`, `alerts_open_incidents` | Current state |
| `alerts_incident_events_total{kind,severity}` | Incident activity (alarms per hour) |
| `alerts_operator_verdicts_total{verdict}` | Verdicts given, revisions included (`none` = an ack without one); the per-incident current verdict is in the API |
| `alerts_suppressed_seconds_total` | Seconds suppressed by maintenance windows |
| `alerts_sensor_to_visible_seconds` | End-to-end latency |
| `alerts_store_commit_seconds` | Store transaction time |
| `alerts_deliveries_total{route,outcome}` | Webhook deliveries |
| `alerts_sse_*` | Stream clients |
| `http_requests_total`, `http_request_duration_seconds` | RED metrics |

## Test

```bash
just check-alerts            # gofmt, vet, golangci-lint, go test -race, govulncheck
go test -run xxx -fuzz FuzzInvariants -fuzztime 60s ./internal/incident
```

| Test | Proves |
|---|---|
| `internal/parity` | Go scores the `test1` fixture within 2e-14 of Python and reproduces its alarm runs at two lines |
| `internal/scorer` | A stream of checks restarted at any second continues exactly, and a dropped reading gives no score; Phase 3's params sha256 is recomputed exactly; wrong pins, unknown fields, other detectors and a CNN champion are refused |
| `internal/incident` (table + 2 fuzz targets) | Debounce, hysteresis, grouping, escalation, suppression, gaps; parity mode equals an independent run oracle; checkpoint → JSON → restore at any second continues identically |
| `internal/history` | A one-second spike survives an hour in 60 points; gaps are null; old readings go and their memory is reused; chart steps hold still while the range slides; reading while appending under `-race` |
| `internal/store` | Idempotent commits, append-only triggers, checkpoint never moves back, ack once; busy readers never hold up a commit; the lists by status read only indexes |
| `internal/route` | Severity rules; retry with the same key, stop after the first 2xx; a redirect, a 4xx or a hung receiver is never a delivery; a store that is busy at start delays pages, not loses them |
| `internal/app` | End-to-end API, ack, SSE resume; graceful stop and restart gives the same log |
| `cmd/alerts` chaos | SIGKILLs the real binary mid-stream until the replay completes. The log equals an uninterrupted run, and every delivery is made with its key |
| `internal/app` `TestLoad` (opt-in) | Sensor-to-visible percentiles for N plants; see `serve/BENCHMARKS.md` |

## Contracts

- Consumes `sensor_frame.v1` (verifies the manifest, sizes and sha256 like the Python consumer).
- Consumes `check_scorer.v1` or `pca_scorer.v1`, each with its frozen params.
- Produces `alert.v1` (`contracts/alert/`) and serves `alerts_api.v1` (`contracts/alerts_api/`).

## Threat model

| Asset | Threat | Mitigation |
|---|---|---|
| Control system | The alert service is used to act on the plant | No write path exists: it only reads frames and writes its own SQLite file and outbound webhooks |
| Model and threshold | A swapped artifact or edited threshold silently changes what alarms | sha256 pins in config; refuses mismatches and unknown fields; provenance on every event |
| Sensor stream | Malformed or hostile frames (NaN, missing tags, duplicates, time travel) | Manifest and hash checks on replay; NaN never alarms and is counted; duplicates, out-of-order frames and frames stamped more than 5 min ahead of their arrival are ignored and counted, and ten of those in a row turn `/readyz` to 503; gaps close incidents |
| Audit log | An incident is edited or deleted after the fact | Append-only table enforced by triggers; acknowledgements, verdicts, resolutions and explanations are new events, never updates, each naming the token that wrote it |
| Operators | Alarm floods or double pages erode trust | Debounce, hysteresis, grouping, maintenance suppression; idempotency keys on every delivery |
| Service availability | Slow consumers or scoring lag exhaust memory | Bounded queues, explicit shedding with a metric, slow SSE clients dropped |
| API | Unauthenticated ack or reading incident data | Bearer tokens with read/ack/annotate scopes (the copilot's `annotate` can never acknowledge or resolve), compared in constant time, stored as sha256; no tokens means loopback only; request bodies capped and strictly decoded. **Gap:** no TLS in process; terminate it at the plant's reverse proxy |
| Webhook targets | Secrets in config or logs | Config holds URLs only; no secrets are read or logged. Signed webhooks are a follow-up |
| Container | Privilege escalation | Distroless static image, non-root user, read-only root filesystem, one writable volume |

## Known limits

- The control checks and PCA only. A CNN or hybrid champion needs `serve/infer` (Rust, ONNX) and `score.v1`; the service refuses such
  a frozen rule rather than serving something else.
- One missing second closes an incident (`stream_gap`). If the alarm goes on it reopens and is routed again, so a feed that
  loses a second a minute pages every minute. A tolerance needs its own decision: it changes what counts as one alarm.
- Severity is derived from the score alone. Per-process grouping (P1–P4) and asset-based routing need tag
  metadata.
- Events carry a W3C `trace_id` and webhooks a `traceparent`, but spans are not exported to an OpenTelemetry
  collector yet (that needs the OTel SDK, a new dependency). No Grafana dashboard JSON yet.
- Evidence holds each top tag's reading at the event second, not a history window (ADR 0018). The tag dictionary
  covers 76 of the 79 HAI 21.03 tags.
- `docker compose up` was first run on the Mac on 2026-12-19: healthy, `/healthz` and `/readyz` 200, the API 401
  without the token and 200 with it. CI does not build the image, so a Dockerfile change needs that run again.
- SQLite allows one writer process. A fleet-wide store would be Postgres behind the same `store` API.
