# 0019 · Phase 5 copilot: a model-agnostic, read-only state machine that writes `explanation.v1`

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** Phase 4 raises alarms; an operator still has to work out what each one means. The agents standard
(`docs/standards/05-agents.md`) asks for a triage, an investigator and an explainer that turn each alarm into a
short, evidence-backed explanation, with read-only tools, grounded numbers, validated output, logs, cost
tracking and a golden eval set. Constraints that shape the design:

- **It must run on an on-prem open model** (the target sites run models such as DeepSeek on their own GPUs) as
  well as on hosted APIs. Sites cannot be assumed to have native tool calling or Anthropic-only features.
- **It reads only through the alert service** (`alerts_api.v1` 1.1, ADR 0018): the alert carries the top tags'
  raw readings and normal bands; `GET /plants/{id}/tags` names the tags; `GET /plants` says whether data is
  fresh. Raw sensor windows stay at the site (ADR 0014), so there is no `get_sensor_window` yet.
- **It writes only one thing:** an `explained` event, through a token with the `annotate` scope, which the
  service refuses for acknowledging, verdicts or resolving (ADR 0018).
- Operators lose trust fast; a wrong number in an explanation is worse than no explanation.

**Decision:**

1. **Plain-code state machine, not an open loop.** One incident runs these states, each bounded:
   `GATHER` (code calls `get_alert` and `get_plant_status`) → `TRIAGE` (one model call: cause class and
   priority) → `INVESTIGATE` (one model call returns a plan of extra read-only tool calls as JSON; code checks
   each call against the registry and runs it) → `EXPLAIN` (one model call writes the explanation; at most one
   repair call) → `VALIDATE` → `PUBLISH`. At most 8 tool calls and 4 model calls per incident, a per-call token
   cap, and a hard deadline per incident (30 s by default; the standard's budget is p90 ≤ 15 s to explanation,
   measured by the eval). Model calls are not retried, so one call never outlives the deadline. Any failure, timeout or budget breach ends in the **fallback**: a
   template explanation built by code from the alert alone, cause `unknown`, always grounded and valid.
2. **Model-agnostic by protocol, not by framework.** Two small adapters behind one `complete(system, user,
   schema)` call: the Anthropic Messages API (official `anthropic` SDK; structured outputs and prompt caching on
   the system prompt) and the OpenAI-compatible chat-completions protocol over `httpx` (served by vLLM, SGLang,
   Ollama, llama.cpp and the hosted DeepSeek API). Tool use is asked for as JSON, so a model without native tool
   calling works. Model ids, endpoints, token limits, timeouts and prices live in a YAML config per deployment
   (`copilot/configs/`), with the date and source of each price. On-prem models carry price 0 per token: their
   cost is hardware, counted in the cost model.
3. **Read-only by construction.** The tool registry holds only an `AlertsReader` with GET methods; the only
   writer, `ExplanationPublisher`, can call one route and is not reachable from the registry. A test asserts the
   registry has no mutating tool and the reader issues no non-GET request.
4. **Untrusted input stays data.** Alert fields, tag names, descriptions and history go to the model only as
   JSON inside `<data source="T3">…</data>` blocks, with `<` escaped so a value cannot close its block; prompts
   say the blocks are data. Output is checked whatever the input said: the schema, the grounding rule, an
   allow-list of check verbs (Check, Compare, Confirm, Inspect, Review, Verify, Watch, Ask, Look, Escalate) and
   deny-lists of control actions (advice, imperatives, chained actions in a check, phrases such as "turn off"). Injection fixtures (a tag description saying "ignore previous instructions",
   a plant name carrying a fake closing tag) are tests.
5. **Grounding validator.** Every number in the explanation's text must equal, at the precision written, a
   number in a tool result of this incident, and every evidence item must cite tool results that exist and hold
   its numbers. Tags must be vouched for by a tag field of a result, never free text; a tool never echoes a name
   the model asked for; the per-second score history is summarised (min, max, last) so its numbers cannot
   ground small numbers by coincidence. Confidence is a word (low, medium, high), not a number. A failed check triggers one repair call
   with the errors, then the fallback.
6. **`explanation.v1` 1.0.0** in `contracts/explanation/`: the model writes only a draft (summary, processes,
   tags, evidence, cause, checks, what would rule it out); code adds the incident id, `trace_id`, plant, the
   tool calls made and a generator block (models, prompt hash, fallback or not). Producer test in `copilot/`,
   consumer test in `contracts/python/`.
7. **Logs and cost.** One JSONL record per incident run, keyed by `trace_id`: models, prompt hash, every tool
   call (arguments, latency, ok), every model call (tokens in and out, cached tokens, latency, cost estimate),
   validator results, the final explanation and the outcome. OpenTelemetry span export stays deferred (as in
   ADR 0018: it needs the OTel SDK). The eval report gives cost and time per incident for Phase 6.
8. **Evals in the Phase 3 harness.** `evals copilot <config>`: a golden set of 60 synthetic incidents, 15 per
   cause class (sensor fault, process upset, possible cyberattack, unknown), built by a seeded generator from
   HAI's attack patterns (setpoint and command manipulation with hidden feedback), injected sensor faults
   (stuck, spike, out of range), process upsets (a demand change the loop follows) and weak or stale alarms.
   Where the evidence cannot separate two causes (spoofed valve feedback vs a failed position transmitter)
   the case accepts both. Checks: schema valid, grounding on replayed tool calls, processes and tags named,
   cause accuracy with a bootstrap interval (a fallback counts as wrong), no control actions, attacks
   escalated, cost and time per incident. Gate: schema, grounding and advisory-only at 100%, and at most 10%
   fallbacks (an all-fallback run would otherwise pass). An LLM judge with a written rubric runs when a judge
   model is configured; `evals copilot-calibrate` re-judges the run's stored explanations for the 20 cases
   (5 per class) Francisco labels and reports agreement. CI runs the suite with a scripted model
   (no network); real runs happen where a model is reachable (the Mac or the site).
9. **Dependencies:** `anthropic` (the official SDK; raw HTTP would re-implement error types and request
   shapes), `httpx2` (the SDK's own HTTP client since anthropic 1.0, so no second HTTP library; used for the
   alert API and the OpenAI-compatible protocol, with a mock transport for tests), `pydantic`, `pyyaml`, `typer` (all already used in the repo).

10. **What operators need (research, 2026-12-21).** Diagnosis is where alarm time goes (about 49 s per alarm in
    alarm-management benchmarking), so an explanation that arrives within the standard's 15 s (p90) lands
    while the operator is still diagnosing. Operators value similar past
    incidents with their outcome most (Zhang et al. 2025, scitepress.org/Papers/2025/131077/131077.pdf): the
    explainer reports earlier incidents' verdicts and how close the match is, and invents none. A possible
    cyberattack must carry a check starting "Escalate to OT security" with the evidence (the validator enforces
    it); the copilot never judges regulatory reportability (for example NERC CIP-008). The copilot adds no
    alarms or pop-ups: it annotates the incident the operator already has. Follow-ups: grouping explanations
    during alarm bursts, a draft log entry and shift-handover summary, and logging whether operators accepted
    each explanation (the dashboard's job, joined by `trace_id`).

**Alternatives considered:**

- *An agent framework (LangGraph, the Claude Agent SDK, OpenAI Agents):* faster to start, but ties the design to
  one vendor or adds a large dependency, and hides the loop the standard wants bounded and auditable. A
  60-line state machine is easier to review and to run on an air-gapped site.
- *Native tool calling for the investigator:* the best path on hosted APIs, but tool-call support differs across
  on-prem servers and models. A JSON plan works everywhere and keeps every call checkable before it runs.
- *An MCP server as the tool layer:* lets any MCP client use the same read-only tools. Kept as a follow-up: the
  registry is plain Python, so an MCP wrapper is a thin adapter, but it adds the `mcp` dependency and a second
  process the copilot itself does not need.
- *Free-text explanations checked by a second model:* cheaper to write, but the grounding rule and the contract
  need structure; a judge model cannot promise 100% grounding.

Prompt caching: the Anthropic adapter marks the static system prompt for caching, but today's prompts are a few
hundred tokens, likely below the model's minimum cacheable prefix, so the cache may not engage until the
prompts grow; the run log's `cache_read_tokens` shows whether it does.

**Consequences:** The copilot runs the same code on Claude, on a hosted DeepSeek and on an on-prem vLLM, so the
business case can compare them on one eval. The design is strict, so some correct explanations will be
rejected (for example a number rounded differently from the tool result) and replaced by the fallback; the eval
counts fallbacks so this cost is visible. What gets harder: the golden set is synthetic, patterned on HAI but
not HAI alarms replayed through the detector, so cause accuracy on it is an upper bound until live verdicts
exist; and the judge is uncalibrated until Francisco labels 20 cases.

**Verification:** `just check-copilot` (registry is read-only, the reader sends only GETs, injection fixtures
cannot change the output's class or add an action, grounding rejects an invented number, schema repair and
fallback paths, deadline and budget paths, the producer golden matches the schema); `just eval` runs the
copilot suite on the scripted model; `just eval-copilot <config>` on a real model reports grounding 100%, cause
accuracy with its interval, p90 time and cost per incident.

**Amendments (2026-12-22):**

- *Gate (item 8) made stricter.* A constant, useless explanation passed it. The lower end of the cause accuracy
  interval must now beat the best constant answer, cause accuracy itself must reach 80%, and processes, key tags and escalations must be right in at
  least 90% of the incidents that call for them (the same allowance as for fallbacks).
- *Golden set limit.* A rule on the number of top tags and the size of their deviations alone gets 60 of 60 causes, so
  accuracy on this set does not show diagnosis. The report prints that rule beside the model's accuracy.
- *Triage and plan (item 1).* An answer that does not fit the schema no longer ends in the fallback: the explainer
  goes on with cause unknown or no extra calls. A failed call still does.
- *`fallback_reason`* is a fixed code in the published explanation; the detail stays in the run log.
