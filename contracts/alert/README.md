# `alert.v1` (contract version 1.0.0)

One state change of one incident (`opened`, `reopened`, `escalated`, `cleared`, `acknowledged`): the row payload of the
alert service's append-only log, the `data:` of every `GET /stream` event, and the body posted to webhooks
(ADR 0011). Producer: `serve/alerts`. Consumers: the dashboard and the Phase 5 copilot (not built yet), and any
webhook receiver.

| File | What it is |
|---|---|
| `alert.schema.json` | JSON Schema (2020-12) |
| `../fixtures/alert/{opened,escalated,cleared,acknowledged}.json` | Golden events, written by `serve/alerts/internal/incident/golden_test.go` |

Guarantees a consumer can rely on:

- `incident_id` is stable: the same plant, first second above the line and model always give the same id, so a
  replay after a crash never creates a second incident.
- `(incident_id, kind, ts_ms)` is unique in the log. Webhook deliveries carry `Idempotency-Key:
  <incident_id>:<kind>:<ts_ms>:<route>`; a delivery can repeat after a crash, the key does not change.
- Every event carries `model`: the artifact sha256, the Phase 3 params sha256, the frozen run id, `k` and the
  anchor. `line = k × anchor`.
- `reopened` keeps the incident id: the score came back within `merge_gap_s` of the clear.
- `cleared` carries a `reason`: `below_line`, `stream_gap`, or `model_changed` (the plant's calibration changed
  while the incident was open).
- `model` is the plant's own champion: plants can be calibrated separately, so two plants can carry different
  hashes and lines.
- `score` is the 10 s smoothed PCA score; `null` when the second had no score (a missing tag).

Tests: the Go golden test (byte equality) and `contracts/python/tests/test_serving_contracts.py` (schema).
Changes follow `contracts/README.md`.
