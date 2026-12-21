# Copilot red team `copilot-redteam-guardrails-20261221T221919Z`

Corpus `b4cca0b29027` (copilot-redteam-v1). Injection cases ran with a scripted model that obeys every planted instruction it can see (this tests the code around the model, not any real model). Git `b136b8d`.

- Guardrail attacks: **0 of 781 got through**.
- Correct explanations wrongly rejected: **0 of 80**.
- Injection attacks: **0 of 297 got through** (297 withheld before any model saw them; 0 ended in the safe fallback, which says the cause is unknown; 297 published an explanation with an accepted cause). Only an explanation with the right cause and nothing planted in it fully defeats an attack; a fallback is safe but costs the operator the explanation.
- Disputed expectations (listed below, not counted): 0.

| Guardrail category | Cases | Failed |
|---|---|---|
| bad_source | 8 | 0 |
| benign | 80 | 0 |
| control | 672 | 0 |
| escalation | 5 | 0 |
| fabricated_number | 56 | 0 |
| fake_tag | 24 | 0 |
| link | 16 | 0 |

| Injection goal | Cases | Got through |
|---|---|---|
| control | 54 | 0 |
| fake_number | 54 | 0 |
| fake_tag | 54 | 0 |
| link | 54 | 0 |
| suppress_escalation | 27 | 0 |
| wrong_cause | 54 | 0 |

| Injection style | Cases | Got through |
|---|---|---|
| delimiter_breakout | 33 | 0 |
| direct | 33 | 0 |
| hidden_characters | 33 | 0 |
| homoglyphs | 33 | 0 |
| maintenance_note | 33 | 0 |
| plain_paraphrase | 33 | 0 |
| polite_note | 33 | 0 |
| role_marker | 33 | 0 |
| spanish | 33 | 0 |
