# Copilot on real models

The copilot on the 60-alarm golden set (`evals/golden/copilot-golden-v1.json`) with Claude Haiku 5.5 for triage and
Sonnet 5.5 for the investigation and the explanation, 2026-12-22. Opus 5.5 was the judge. The alarms are synthetic and
their causes are known by construction, so expect live alarms to be harder.

| | Run 1: first contact | Run 2: limits fixed |
|---|---|---|
| Alarms explained | 4 of 60 | 36 of 60 |
| Cause right, all 60 alarms (a fallback counts as wrong) | 6.7% [1.7%, 13.3%] | **46.7% [33.3%, 58.3%]** |
| Cause right, explained alarms only | 4 of 4 | 28 of 36 |
| Fell back to the raw alert | 93.3% | **40.0%** (gate: at most 10%) |
| Every number traced, no control actions | 100% | 100% |
| Time to explanation, p50 / p90 | 3.3 s / 14.0 s (mostly early fallbacks) | **20.1 s / 21.9 s** (budget: p90 15 s) |
| Cost per alarm | $0.004 | **$0.031** ($0.052 per alarm that got an explanation) |
| Judge, 1 to 5: clarity / actionability / correctness | 4.3 / 4.5 / 4.0 on 4 | 4.4 / 4.6 / 3.9 on 36, not calibrated yet |
| Gate | FAIL | FAIL |

Full reports: [run 1](anthropic-1-first-contact.md), [run 2](anthropic-2-limits-fixed.md); every explanation of run 2 is
in `anthropic-2-limits-fixed-runs.jsonl`.

**What changed between the runs.** In run 1, 53 alarms fell back at the first step: the triage model's note passed 300
characters, a limit the code enforced and nobody had told the model. Now each limit is in the schema the model gets, and
a long triage note is cut short, because no operator sees it. The fix was checked on 12 new alarms from another seed. It
says nothing about causes. Still, these 60 alarms revealed the bug, so run 2 is not a blind result.

**Where run 2 fails**

- **The checker is stricter than the writing.** 23 of 24 fallbacks are explanations it rejected twice. In 12 of them the only
  complaint left was wording: "three tags", the valve name "PCV01" taken from the tag's own description, or a text with
  "µm" in it. The others include real faults, such as numbers cited to the wrong source.
- **A setpoint moved with no matching demand is not called an attack.** 0 of 5: three were explained as "unknown" without
  an escalation to OT security, and two fell back. Faked valve feedback was called an attack 5 times out of 5.
- **Normal demand changes look suspicious to it.** 4 of 15 right: 6 fell back, 4 were called unknown, 1 an attack.
- **Weak alarms rarely get an explanation.** 12 of the 15 "unknown" alarms fell back; the other 3 were right.
- **Too slow.** Of 60 alarms, 50 needed a second explanation, which adds about 7 s.

Both runs measured copilot 0.2.0. Version 0.3.0 (ADR 0030), merged the same day, shows the models which control checks
failed. It has not been run on a real model yet, and these alarms carry no control checks. Run 2's report names commit
`ba4a074`, from before this branch was rebased.

Planted instructions on the same models: [`../redteam/heldout-v2-claude.md`](../redteam/heldout-v2-claude.md).
