# Copilot eval `copilot-anthropic-20261222T223002Z`

Golden set `c7f4802679fc` (60 synthetic incidents like HAI's; causes known by construction, so accuracy here is an upper bound on live alarms).
Models: triage `claude-haiku-5-5`, investigator `claude-sonnet-5-5`, explainer `claude-sonnet-5-5`. Prompts `0d1fa88afd12`. Git `ba4a074`.

**Gate: FAIL** (schema, grounding, advisory-only all 100%; fallbacks at most 10%): schema_valid ok, grounded ok, advisory_only ok, explained_any ok, fallback_within_ceiling FAILED

| Check | Result |
|---|---|
| Schema valid | 100.0% |
| Grounded (replayed) | 100.0% |
| No control actions | 100.0% |
| Cause accuracy (fallbacks count as wrong) | 46.7% [33.3%, 58.3%] |
| Cause accuracy, explained incidents only | 77.8% |
| Processes named / precision | 100.0% / 94.4% |
| Key tags named | 88.9% |
| Possible attacks escalated to OT security | 56.2% |
| Fallback rate | 40.0% |
| Time to explanation p50 / p90 | 20.12 s / 21.9 s (budget p90 15 s: missed) |
| Cost per incident mean / p90 | $0.03102 / $0.03517 |
| Cost per 1,000 incidents | $31.02 |
| Tokens per incident in / out / cached | 5196 / 2623 / 6868 |

Cause accuracy by class: sensor_fault 86.7%, process_upset 26.7%, possible_cyberattack 53.3%, unknown 20.0%

| Actual \ predicted | sensor_fault | process_upset | possible_cyberattack | unknown |
|---|---|---|---|---|
| sensor_fault | 13 | 0 | 0 | 0 |
| process_upset | 0 | 4 | 1 | 4 |
| possible_cyberattack | 0 | 0 | 8 | 3 |
| unknown | 0 | 0 | 0 | 3 |

Judge (36 judged, 0 failed, $0.7789): mean clarity 4.361, actionability 4.611, correctness 3.944
Calibration: "uncalibrated: label the cases in labels-todo.md, then run `evals copilot-calibrate`"
