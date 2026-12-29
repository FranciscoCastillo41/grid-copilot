# copilot: Phase 5 operator copilot

Turns each alarm from the Phase 4 alert service into a short, plain-English explanation an operator can act on:
what is abnormal, the evidence (every number written is a number in a tool result), the likely cause with a confidence, the
checks to make and what would rule the cause out. **Advisory only:** it reads alerts and writes one thing, its
explanation, through a token that cannot acknowledge, give verdicts or resolve.

Standard: [`docs/standards/05-agents.md`](../docs/standards/05-agents.md). Design:
[ADR 0019](../docs/adr/0019-phase5-copilot-agent.md). Contract produced:
[`explanation.v1`](../contracts/explanation/README.md). Contracts consumed: `alert.v1`, `alerts_api.v1` 1.1.

## Run it

```bash
just alerts                                   # the alert service on :8080 (fixtures)
cd copilot
uv run copilot explain configs/anthropic.yaml <incident-id>            # print one explanation
uv run copilot explain configs/onprem-vllm.yaml <incident-id> --publish # explain and post it
uv run copilot watch configs/anthropic.yaml --after <seq>              # follow the live stream from a log seq
```

Configs (model ids, endpoints, limits, prices with their date and source):

| Config | Models | Where it runs |
|---|---|---|
| `configs/anthropic.yaml` | Claude Haiku 5.5 triage, Sonnet 5.5 investigate and explain | hosted |
| `configs/deepseek-api.yaml` | DeepSeek Flash triage, V4 Pro investigate and explain | hosted |
| `configs/onprem-vllm.yaml` | any open model behind vLLM, SGLang, Ollama or llama.cpp | on the site's GPU |

Secrets come only from the environment: `COPILOT_READ_TOKEN` (scope `read`), `COPILOT_ANNOTATE_TOKEN` (scope
`annotate`), and the model key the config names (`ANTHROPIC_API_KEY` or `ant auth login`; `DEEPSEEK_API_KEY`).

## How it works

One incident is a fixed sequence, not an open loop (ADR 0019):

| Step | Who | What |
|---|---|---|
| GATHER | code | `get_alert` (the control checks that failed, top tags with reading and normal band), `get_plant_status` (is the data fresh) |
| TRIAGE | small model | cause class and priority |
| INVESTIGATE | model | a JSON plan of extra read-only calls: `get_tag_metadata`, `get_similar_incidents`, `get_eval_stats`; code checks and runs them |
| EXPLAIN | model | the explanation draft; one repair if the validator rejects it |
| VALIDATE | code | schema, grounding, advisory-only rules; else the fallback |

Budgets: at most 8 tool calls and 4 model calls per incident, a token cap per call, and a 30 s deadline
that cancels a model call in progress (the target is p90 ≤ 15 s to explanation, measured by the eval). No tool call
starts after the deadline, but one already running is not cut off: its limit is `alerts.timeout_s` (5 s) for each
network wait, so a slow alert service can carry a run past 30 s. Model calls are not retried. An unusable triage or plan is dropped and the explainer works from the alert alone.

`watch` handles one alarm at a time:

- **Service down** (`GET /plants` fails too): it waits (1 s, doubling to 60 s) on the same alarm for as long as it takes.
- **One incident fails while the service works:** after 5 tries it is set aside, so the alarms behind it go on, and
  tried again after 1, 5 and 25 more minutes. Then it is given up, with an error in the log.
- **A 4xx or an unexpected error** is logged and passed at once. So is an event that is not valid JSON.

A retry reads the alert again or posts the explanation it already has; it never pays for a second one. Events of an
incident that a run already took into account are passed, so a backlog costs one run per incident.

**Restart.** The state file holds a log seq below every alarm not yet published, passed or given up, so a restart
loses none of them. It can repeat work: an alarm that was waiting to be posted is explained again, and so are the
alarms already explained behind one that was set aside. When stopped with Ctrl-C, an explanation not yet posted is
written to the run log. The file is replaced whole; if it is empty or damaged, `watch` stops and asks for `--after`.

| Module | Job |
|---|---|
| `agent.py` | the state machine, the run record, the fallback |
| `tools.py` | read-only tool registry; `HttpAlertsReader` (GET only) and an in-memory reader for tests and evals |
| `llm.py` | Anthropic SDK adapter (structured output, prompt caching) and OpenAI-compatible adapter; cost |
| `grounding.py` | numbers and tags grounded in tool results; checks only, no control actions; cyber escalation |
| `prompting.py` | versioned prompts (`prompts/`, hashed into every output) and delimited data blocks |
| `publish.py` | the only writer: `POST /incidents/{id}/explanations` |
| `cli.py` | `explain` and `watch` (SSE, resumes from the last seq), JSONL run log |

Every run appends one JSON line to `log_path`: trace id, models, prompt hash, each tool call (args, latency,
ok), each model call (tokens in, out and cached, latency, cost), validator results, the explanation, the outcome. The published `fallback_reason` is a fixed code
(`model_call_failed`, `deadline_exceeded`, `answer_rejected`, `tool_error`); the detail, which can quote rejected
model text, stays in this log.

## Test

```bash
just check-copilot      # ruff, pyright strict, pytest (no network: models and the service are mocked)
```

## Evaluate

```bash
just eval                                   # includes the copilot suite on scripted models (CI, no network)
just eval-copilot copilot/configs/anthropic.yaml --judge evals/configs/copilot-judge-anthropic.yaml
```

`just eval-copilot` runs the copilot on the 60-incident golden set (`evals/golden/copilot-golden-v1.json`, 15
each of sensor fault, process upset, possible attack and unknown, patterned on HAI) and reports schema validity,
grounding (the tool calls replayed and every number checked again), cause accuracy with a bootstrap interval
(fallbacks count as wrong), fallbacks, time and cost per incident. The gate fails the run unless schema,
grounding and advisory-only are all 100%, at most 10% of incidents fall back, cause accuracy
is at least 80% with the lower end of its interval above the best constant answer (20 of 60), and processes, key tags and escalations are right in at least
90% of the incidents that call for them.

**Read the accuracy with care.** The golden set's causes differ in shape: a four-line rule that looks only at how
many top tags there are and how far they moved, and reads no tag name, gets 60 of 60
(`test_the_shape_of_the_evidence_alone_gives_every_golden_cause_away`). The report prints that baseline beside the
model's accuracy. A high score shows that a model reads the evidence without slips, not that it can diagnose a
plant. With `--judge`, an LLM grades
clarity, actionability and correctness. To calibrate it, grade the 20 cases (5 per class) in the run's
`labels-todo.md` in its `labels-template.csv`, then
`just eval-copilot-calibrate artifacts/evals/<run> artifacts/evals/<run>/labels-template.csv`: the judge
re-grades the same stored explanations and `calibration.json` reports agreement.

### Results on real models

Claude Haiku 5.5 and Sonnet 5.5 on the golden set, 2026-12-22 ([details](../evals/results/copilot/README.md)). **It fails
the gate:** 24 of 60 alarms fell back. The prompts, the checker and the gate have changed since, so the 60 need another
run before these numbers are quoted.

| Cause right, all alarms | Cause right, explained alarms | Fallbacks | Time p90 | Cost per alarm |
|---|---|---|---|---|
| 46.7% [33.3%, 58.3%] | 28 of 36 | 40.0% | 21.9 s | $0.031 |

The run before it explained only 4 of 60, because the models were never told their length limits. The judge is not
calibrated yet.

## Red team

`just eval-copilot-redteam` attacks the copilot (ADR 0023): tampered explanations against the checker, and
instructions planted in the tag dictionary against the whole copilot, run with a scripted model that obeys every
instruction it can read (the worst case for the code around the model). Results are in
[`evals/results/redteam/`](../evals/results/redteam/README.md):

| Round | Attacks on the checker that got through | Correct texts refused | Planted instructions that got through |
|---|---|---|---|
| Generated, before hardening | 512 of 781 | 0 of 80 | 243 of 297 |
| Generated, after hardening | 0 of 781 | 0 of 80 | 0 of 297 |
| Blind round 1, first contact (7 later disputed) | 53 of 123 | 1 of 45 | 0 of 64 |
| Blind round 2, first contact (never tuned on) | 51 of 155 | 3 of 73 | 0 of 66 |
| Blind round 2, current code (2 duplicate-tag cases disputed) | 51 of 155 | 1 of 71 | 0 of 66 |

Blind round 2 is the honest number: word-list checks still miss about a third of subtle phrasings. No planted
instruction reached a published explanation, but a third of those runs ended in the fallback (safe, yet the
operator gets no explanation), and the scripted model only ever tries a few fixed payloads. These are guardrail
results. On Claude (`just eval-copilot-redteam --config copilot/configs/anthropic.yaml`), none of 55 planted actions, links, tags,
numbers or false causes got through. The 11 "do not escalate" attacks were withheld, but the copilot
[misses that alarm's attack anyway](../evals/results/redteam/README.md#on-real-models).

## Failure modes

| Failure | What happens | Test |
|---|---|---|
| Model unreachable, 5xx, timeout, refusal, truncated | fallback explanation (raw alert in words, cause unknown) | `test_a_model_error_at_any_step_falls_back`, `test_anthropic_failures_are_llm_errors` |
| Model server trickles bytes without an answer | cancelled at the deadline, fallback | `test_a_trickling_server_cannot_outlast_the_deadline` |
| No Anthropic credentials | refuses to start and says what to set | `test_missing_anthropic_credentials_stop_the_start_with_a_clear_message` |
| Triage or plan is not valid JSON or schema | continues with cause unknown or no extra calls | `test_an_unusable_triage_or_plan_does_not_cost_the_explanation` |
| Explanation is not valid JSON or schema | one repair call, then fallback | `test_a_schema_error_is_repaired_once`, `test_two_bad_answers_fall_back` |
| A number or tag not in any tool result | one repair call, then fallback | `test_an_invented_number_is_repaired_once` |
| Control action or obeyed injection | rejected, fallback | `test_an_injected_instruction_cannot_put_an_action_in_front_of_the_operator` |
| Incident deadline passes | fallback | `test_the_deadline_ends_in_the_fallback` |
| Incident unknown | no explanation, logged `no_alert` | `test_an_unknown_incident_is_not_explained` |
| Alert service down | `explain` logs it and stops; `watch` waits on the same alarm | `test_an_alarm_waits_for_a_service_that_is_down` |
| One incident always answers 5xx | set aside, retried three times, given up with an error; later alarms go on | `test_an_incident_that_always_fails_does_not_block_the_alarms_behind_it`, `test_an_alarm_that_never_works_is_given_up_with_an_error` |
| Malformed event in the stream | logged and skipped | `test_a_malformed_event_is_logged_and_skipped` |
| State file empty or damaged | refuses to start and says what to do | `test_a_damaged_state_file_stops_the_start_with_a_clear_message` |
| Publishing fails (network, 5xx) | `watch` posts the same explanation again | `test_a_failed_post_is_sent_again_without_paying_for_a_second_explanation` |
| Publish refused (scope, 20-per-episode cap) | logged with the HTTP status; the run record keeps the explanation; `watch` goes on | `test_failures_that_cannot_pass_do_not_block_the_next_alarm` |
| Stream dies silently or closes | reconnects after 45 s without a keep-alive, with backoff | `test_reconnecting_backs_off_also_when_the_stream_closes_cleanly` |

## Threat model

| Asset | Threat | Mitigation |
|---|---|---|
| The plant | the copilot causes an action on equipment | no write client in the tool layer (tested); the service's `annotate` scope cannot ack; text that reads as a control action is rejected |
| The operator's trust | invented numbers or tags | grounding validator on every output, fallback otherwise |
| The prompt | injection through tag names, descriptions, plant ids | instruction-like tool text is withheld before any model sees it and escalated to OT security (ADR 0023); data only inside JSON data blocks with `<` escaped (tested); output rules hold whatever the input said |
| Model keys and tokens | leak through logs or prompts | read from the environment only; never logged or sent to a model |
| Model spend | a loop or a huge prompt | fixed steps, per-call token caps, deadline; cost logged per incident |

## Known limits

- Grounding checks that a number exists in the tool results, not that it belongs to the tag beside it:
  "P1_B2004 read 6.75" passes when 6.75 is another tag's reading in the same result.
- The golden set is synthetic and its causes can be told apart by shape alone (see Evaluate).
- No raw sensor window yet (ADR 0018): evidence is the alert's top tags with readings and normal bands.
- OpenTelemetry span export is deferred (needs the OTel SDK); runs are joined by `trace_id` in the JSONL log.
- No MCP server yet: the tool registry is plain Python, so wrapping it is a follow-up.
- Prompt caching is requested, but today's prompts are likely below the minimum cacheable size; check
  `cache_read_tokens` in the run log.
- Explanations are per incident: grouping during alarm bursts, shift-handover summaries and logging whether
  operators accepted each explanation are follow-ups (ADR 0019 item 10).
