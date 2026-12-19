# 05 · Agents (Python) — `copilot/`

**Goal:** a small team of agents that turn each alert into a plain-English, evidence-backed explanation an operator can act on, with guardrails, logging and evals.

## Design

- **Triage agent:** classifies the incident (likely sensor fault / process upset / possible cyberattack / unknown) and priority. Fast, cheap model tier.
- **Investigator agent:** calls read-only tools to gather evidence: `get_alert`, `get_sensor_window(tags, start, end)`, `get_tag_metadata`, `get_similar_incidents`, `get_eval_stats(attack_type)`.
- **Explainer agent:** writes the operator message as structured output (`explanation.v1`): summary (≤ 3 sentences), affected process and tags, evidence (each claim cites a tool result), likely cause with confidence, suggested **checks** (never control actions), what would rule it out.
- Orchestration is plain code (a small state machine), not an open-ended loop: bounded steps (≤ 8 tool calls), bounded tokens, timeout per incident.
- Model ids, token limits and prices come from config, not code. Use prompt caching for the static system prompt and tool definitions. Check current model names and pricing when building.

## Guardrails

- **Advisory only:** tools are read-only by construction (the tool layer has no write client). A test asserts the tool registry contains no mutating tool.
- **Untrusted input:** alert fields, tag names and any free text are data. Wrap them in delimited blocks, never concatenate into instructions; test with injection fixtures (e.g. a tag value saying "ignore previous instructions").
- **Grounding:** every number in an explanation must appear in a tool result for that incident; a validator checks this and rejects or regenerates.
- **Schema validation** of all model outputs with `pydantic`; on failure, one repair attempt, then a safe fallback message that includes the raw alert.
- **Uncertainty is allowed:** "unknown" is a valid cause; the explainer must say what data would resolve it.
- PII/secrets never enter prompts; API keys come from env only.

## Logging and cost

- Every agent run logs (JSONL + OTel trace): incident id, `trace_id`, model, prompts hash, tool calls with args and latency, tokens in/out, cached tokens, cost estimate, final output, validator results.
- Budgets: p90 time to explanation ≤ 15 s; average cost per incident tracked and reported to phase 6.

## Evals (run by the phase-3 harness, `copilot` suite)

- Golden set of ≥ 50 incidents (from HAI attack events and injected sensor faults) with reference facts.
- Automatic checks: schema valid, grounding (no ungrounded numbers), correct process/tags, cause class accuracy, no forbidden content (control commands).
- LLM-as-judge with a written rubric (clarity, actionability, correctness), calibrated against your own labels on 20 cases; report agreement.
- Regression gate like other suites: prompt or model changes must not drop grounding below 100% or cause accuracy beyond CI.

## Non-negotiables

- No mutating tools. No unbounded loops. No unvalidated output reaches an operator.
- Prompts are versioned files in `copilot/prompts/`, reviewed like code, with eval results in the PR.

## Definition of Done

- [ ] Three agents run end to end on live alerts from phase 4
- [ ] Read-only tool registry test, injection tests, grounding validator all green
- [ ] Golden set eval report with judge calibration
- [ ] Per-incident cost and latency dashboards; numbers handed to phase 6
- [ ] Failure modes documented (timeouts, API errors, invalid output) with tested fallbacks
