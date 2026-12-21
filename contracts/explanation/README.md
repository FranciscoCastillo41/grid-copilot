# `explanation.v1` (contract version 1.0.0)

The Phase 5 copilot's explanation of one incident for an operator (ADR 0019). Producer: `copilot/`. Consumers:
the alert service stores it as sent inside an `alert.v1` `explained` event (ADR 0018; it checks only that it is a
JSON object naming its `schema`, at most 32 KiB), and the dashboard shows it.

| File | What it is |
|---|---|
| `explanation.schema.json` | JSON Schema (2020-12) |
| `../fixtures/explanation/{llm,fallback}.json` | Goldens written by `copilot/tests/test_agent.py` (`pytest --update-goldens`) |

Guarantees a consumer can rely on:

- Advisory only: `checks` are things a person can check; the copilot refuses any text that reads as a control
  action before it is written.
- Grounded: every number in the text is a number from one of `tool_calls`' results for this incident, and each
  `evidence` item cites the calls that hold its numbers.
- `trace_id` is the `trace_id` of the alert event explained (the newest `opened`, `reopened` or `escalated`).
- `generator.kind` is `fallback` when no checked model answer was available: then the cause is `unknown` and the
  text is the raw alert in words, with `generator.fallback_reason`.
- `cause.class` is one of `sensor_fault`, `process_upset`, `possible_cyberattack`, `unknown`; confidence is a word.

Tests: `copilot/tests/test_agent.py` (producer: goldens equal what the copilot writes, and validate) and
`contracts/python/tests/test_serving_contracts.py` (consumer: schema, fits an `explained` event).
