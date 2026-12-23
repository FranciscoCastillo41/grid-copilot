# Copilot eval `copilot-anthropic-20261222T220113Z`

Golden set `c7f4802679fc` (60 synthetic incidents like HAI's; causes known by construction, so accuracy here is an upper bound on live alarms).
Models: triage `claude-haiku-5-5`, investigator `claude-sonnet-5-5`, explainer `claude-sonnet-5-5`. Prompts `0d1fa88afd12`. Git `b5d3ca7`.

**Gate: FAIL** (schema, grounding, advisory-only all 100%; fallbacks at most 10%): schema_valid ok, grounded ok, advisory_only ok, explained_any ok, fallback_within_ceiling FAILED

| Check | Result |
|---|---|
| Schema valid | 100.0% |
| Grounded (replayed) | 100.0% |
| No control actions | 100.0% |
| Cause accuracy (fallbacks count as wrong) | 6.7% [1.7%, 13.3%] |
| Cause accuracy, explained incidents only | 100.0% |
| Processes named / precision | 100.0% / 94.4% |
| Key tags named | 86.7% |
| Possible attacks escalated to OT security | 0.0% |
| Fallback rate | 93.3% |
| Time to explanation p50 / p90 | 3.288 s / 13.95 s (budget p90 15 s: met) |
| Cost per incident mean / p90 | $0.004057 / $0.0206 |
| Cost per 1,000 incidents | $4.057 |
| Tokens per incident in / out / cached | 1096 / 671.9 / 1678 |

Cause accuracy by class: sensor_fault 13.3%, process_upset 13.3%, possible_cyberattack 0.0%, unknown 0.0%

| Actual \ predicted | sensor_fault | process_upset | possible_cyberattack | unknown |
|---|---|---|---|---|
| sensor_fault | 2 | 0 | 0 | 0 |
| process_upset | 0 | 2 | 0 | 0 |
| possible_cyberattack | 0 | 0 | 0 | 0 |
| unknown | 0 | 0 | 0 | 0 |

Judge (4 judged, 0 failed, $0.09019): mean clarity 4.25, actionability 4.5, correctness 4
Calibration: "uncalibrated: label the cases in labels-todo.md, then run `evals copilot-calibrate`"
