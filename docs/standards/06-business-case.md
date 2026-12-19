# 06 · Business case — `business/`

**Goal:** a one-page case (plus appendix) that a plant manager, CISO or hiring manager can read in three minutes: what it costs, what it saves, and how sure we are.

## Structure (one page)

1. **Problem** in the buyer's terms: unplanned downtime, missed attacks, alarm fatigue.
2. **What it does:** one diagram, three sentences.
3. **Results:** detection rate, false alarms/day, time to detect, explanation quality, each with its eval run id and CI.
4. **Cost to run:** infra $/month at the stated scale, LLM $/incident and $/month, engineering upkeep.
5. **Value:** avoided downtime, analyst hours saved, risk reduction, as ranges (low / base / high).
6. **ROI and payback** with the key assumptions named.
7. **Risks and limits:** simulated testbed data, dataset size, what a pilot would need to prove.
8. **Next step:** a concrete pilot proposal (scope, duration, success metrics).

## Evidence rules

- Every performance number comes from an `eval_report.v1` or benchmark file, cited by run id.
- Every cost or industry number has a source (link + date) or is labelled **assumption** in an assumptions table.
- Sensitivity analysis: show how ROI moves with the 3 assumptions that matter most (e.g. downtime $/hour, false alarm handling minutes, incident rate). A tornado chart is ideal.
- The calculation lives in code (`business/model.py` or a spreadsheet generated from it) so numbers regenerate when evals change; CI fails if the doc's numbers drift from the model.

## Quality bar

- Plain English, no jargon without a definition. Numbers rounded to what the evidence supports.
- Honest framing: HAI is a testbed; say what transfers and what does not.
- Reviewed against a checklist: could a sceptical CFO find an unsupported number? Could a security lead find an overclaim?

## Definition of Done

- [ ] One-page case + appendix with assumptions table and sources
- [ ] Numbers generated from code and eval reports; drift check in CI
- [ ] Sensitivity analysis on top 3 assumptions
- [ ] Pilot proposal with measurable success criteria
- [ ] A 5-minute demo script that walks the stack end to end
