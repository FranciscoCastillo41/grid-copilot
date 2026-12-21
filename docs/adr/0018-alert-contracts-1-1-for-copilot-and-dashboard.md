# 0018 · `alert.v1` and `alerts_api.v1` 1.1: what the copilot and the dashboard need from the alert service

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** A review of the Phase 4 alert service before Phase 5 (doc "Go alert service: review and design
walkthrough", 2026-12-21) found that the service could not yet give the copilot or the dashboard what their
standards ask for:

- The serving standard makes "traces with the sample's `trace_id`" non-negotiable, and the agents standard logs
  every run by `trace_id`. No alert carried one, so an explanation could not be joined to the alarm behind it.
- The copilot must ground every number it writes in a tool result (agents standard). An alert carried only each
  top tag's z-score. The fleet design (ADR 0014) keeps raw sensor data at the site and runs the copilot centrally,
  so the readings the copilot needs have to travel with the alert.
- An explanation that says "P1_FCV03D" means nothing to an operator. The service knew no tag meanings.
- The dashboard must never hide stale data (dashboard standard), and the copilot must not explain silence. The
  API had no per-plant freshness, only a readiness string.
- Operator verdicts are the live false-alarm meter, and false alarms are the main operating cost (cost model,
  2026-12-19). But the first acknowledgement's verdict was final: an "unsure" could never become
  "false_alarm". Both the serving and dashboard standards also ask for resolve, which did not exist.
- Francisco chose (2026-12-21) to keep the copilot's explanations in the alert log, written through a new
  `annotate` scope that cannot acknowledge, rather than in a separate copilot store.

**Decision:** both contracts go to **1.1.0**. Every change adds a field, a kind or a route, and nothing is
removed or renamed, so events already in a log from before the upgrade still validate against 1.1. The 1.0
schemas are closed (`additionalProperties: false`, a fixed `kind` enum), so a consumer that validates strictly
against 1.0 rejects 1.1 events and must upgrade; there is none yet. When the service reads a 1.0 event back from
its log it derives the missing `trace_id` (the same function as below) and leaves the tag readings absent, never
0, so every event it serves (log, stream, webhook) is valid 1.1.

1. **`trace_id`** on every event: the W3C trace id (32 hex) derived from the event's unique key,
   `sha256("trace|" + incident_id + "|" + kind + "|" + ts_ms)`, first 16 bytes. A replay after a crash gives the
   same id. Webhooks send it as `traceparent: 00-<trace_id>-<span>-01`, the span id derived from the
   idempotency key. Exporting OpenTelemetry spans to a collector needs the OTel SDK, a new dependency, and is
   left to its own decision.
2. **Readings in the evidence:** each `top_tags` entry adds `value` (the raw reading that second), `normal_mean`
   and `normal_std` (the tag's training mean and standard deviation, from the scorer artifact), all in the tag's
   unit. They come from the frame itself, so replays stay byte-identical and the checkpoint does not grow. A
   per-tag history window is not added: it would have to be checkpointed (about 47 tags × 60 s per plant) to
   keep replays exact.
3. **New event kinds, written only through the API and never routed:** `verdict` (an operator's assessment; the
   latest in an episode wins, every one stays in the log), `resolved` (an operator closed the incident in this
   system, once it has cleared; resolving also acknowledges) and `explained` (the copilot's explanation, stored
   as sent: a JSON object naming its own `schema`, at most 32 KiB, so `explanation.v1` can evolve without this
   service). API events add `client`, the name of the token that wrote them, so the audit trail records which
   console or agent acted, not only the operator name in the body. Every API write is idempotent: a repeated
   ack, resolve, identical verdict or identical explanation (the same JSON value, whatever its whitespace or key
   order) returns the standing event and writes nothing. Explanations are capped at 20 per episode, so an
   `annotate` token cannot grow the log without bound. A reopened incident is a new episode: it needs
   acknowledging, a verdict and resolving again, as before.
4. **API:** `POST /incidents/{id}/verdict` and `/resolve` (scope `ack`), `POST /incidents/{id}/explanations`
   (new scope `annotate`, which can read and explain but never acknowledge, give verdicts or resolve; `ack`
   cannot explain). Only a cleared incident can be resolved (`409 incident_active` otherwise), so a live alarm,
and any escalation of it, never drops out of the open views. Status `resolved` wins over `cleared`, `cleared`
over `acknowledged`. `GET /plants` gives
   each plant's state, last frame (sensor time, arrival time, age in seconds), frame counts, open incident,
   model and line. `GET /plants/{id}/tags` gives every input tag with its process, whether the model uses it,
   its normal band and, from an optional tag dictionary (`tag_dictionary` in the config), its description, unit
   and range. `serve/alerts/configs/tags-hai.json` is that dictionary for HAI, taken from the HAI technical
   details (CC BY-SA 4.0); it covers 76 of the 79 HAI 21.03 tags (`P2_CO_rpm`, `P2_HILout` and `P2_SIT02` are not
   in the table).

**Alternatives considered:**
- *A separate copilot store for explanations:* keeps the alert service strictly read-only for the copilot, but
  the dashboard would join two APIs and two live streams, and the audit trail would not show what the operator
  was told. Francisco chose the alert log.
- *Raw sensor windows served by the alert service (`GET /plants/{id}/window`):* the most evidence, but the edge
  box would need a sensor history store, and a central copilot could not reach it across the one-way link of
  ADR 0014. The readings in the alert cover the first explanations; a window can come later at the edge.
- *Mutable verdicts (update the ack):* simplest, but breaks the append-only log that is the audit trail.
- *`alert.v2`:* not needed, because nothing is removed or renamed.

**Consequences:** Phase 5 can log by `trace_id`, ground numbers in the alert, name tags in plain words and post
explanations without an operator's powers. The dashboard can show freshness, revise verdicts and resolve. What
gets harder: the alert log now holds advisory text from an LLM (bounded, schema-named, never routed, and written
only with the `annotate` scope). The verdict metric `alerts_operator_verdicts_total` now counts every verdict
given, revisions included; the false-alarm rate per incident comes from the API's current verdicts. A tag
dictionary must be kept per plant type; per-site tag maps are `tag_map.v1` (ADR 0014).

Consumers updated in the same PR: `contracts/python/tests/test_serving_contracts.py` (schema, goldens, OpenAPI
examples) and the service's own tests. The copilot and the dashboard do not exist yet.

**Verification:** golden `alert.v1` fixtures for every kind but `reopened` (shaped like `opened`), byte-equal to
the Go structs' encoding and valid against both schemas; a test that a 1.0 event still validates, and a store
test that a 1.0 event read back through the log, the stream and the outbox comes out with a derived `trace_id`
and no tag readings; store tests for revisable verdicts, resolve (refused while in alarm), explain (repeats and
cap) and reopen; a pipeline test that reads plant status while workers write it, under `-race`; a scorer test
that each top tag's reading and normal band are the right tag's; API tests for every scope pairing, the operator
lifecycle, `/plants` and `/plants/{id}/tags`; the chaos test still gives a log identical to an uninterrupted run with the new fields.
