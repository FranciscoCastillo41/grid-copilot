# `alert.v1` (contract version 1.2.0)

One state change of one incident: the row payload of the
alert service's append-only log, the `data:` of every `GET /stream` event, and the body posted to webhooks
(ADR 0011). Producer: `serve/alerts`. Consumers: the dashboard and the Phase 5 copilot (not built yet), and any
webhook receiver.

| File | What it is |
|---|---|
| `alert.schema.json` | JSON Schema (2020-12) |
| `../fixtures/alert/{opened,escalated,cleared,acknowledged,verdict,resolved,explained}.json` | Golden events, written by `serve/alerts/internal/incident/golden_test.go` |

Kinds. From the incident engine (sensor time, routed to webhooks by severity rules): `opened`, `reopened`,
`escalated`, `cleared`. From the API (wall time, never routed): `acknowledged`, `verdict`, `resolved` and
`explained` (1.1, ADR 0018).

Guarantees a consumer can rely on:

- `incident_id` is stable: the same plant, first second above the line and model always give the same id, so a
  replay after a crash never creates a second incident.
- `(incident_id, kind, ts_ms)` is unique in the log. Webhook deliveries carry `Idempotency-Key:
  <incident_id>:<kind>:<ts_ms>:<route>`; a delivery can repeat after a crash, the key does not change.
- Every event carries `model`: the artifact sha256, the frozen params sha256, the frozen run id, `k` and the
  anchor. `line = k × anchor` (the control checks have anchor 1).
- `reopened` keeps the incident id: the score came back within `merge_gap_s` of the clear.
- `cleared` carries a `reason`: `below_line`, `stream_gap`, or `model_changed` (the plant's calibration changed
  while the incident was open).
- `model` is the plant's own champion: plants can be calibrated separately, so two plants can carry different
  hashes and lines.
- `score` is the detector's smoothed score: PCA's over 10 s, or for the control checks the worst error over 3 s in
  units of that check's largest normal error. `null` when the second had no score (a missing tag, or the
  checks still filling their 63 s of history).
- 1.1: `trace_id` (32 hex) is derived from the event's unique key, so it is stable across replays; webhooks send
  it as `traceparent`. Each `evidence.top_tags` entry carries the raw `value` and the tag's `normal_mean` and
  `normal_std` (training statistics), in the tag's unit. API events carry `client`, the token name that wrote
  them. `verdict` events revise the incident's verdict (the latest in an episode wins); `resolved` closes it in
  this system; `explained` carries the copilot's `explanation`, a JSON object naming its own `schema`.
- 1.2: `evidence.checks` names up to three control checks above the alarm line, worst first, with loop, meaning, reading and
  expected reading (ADR 0030). Absent under PCA. It only adds, so 1.1 events still validate.
- 1.1 only adds: events written by a 1.0 producer (no `trace_id`, no tag values) still validate, and the
  service derives their `trace_id` when it reads them back. A strict 1.0 validator rejects 1.1 events (the 1.0
  schema is closed), so consumers must upgrade to 1.1.

Tests: the Go golden test (byte equality) and `contracts/python/tests/test_serving_contracts.py` (schema).
Changes follow `contracts/README.md`.
