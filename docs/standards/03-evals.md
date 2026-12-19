# 03 · Evals (Python) — `evals/`

**Goal:** score any model automatically and honestly, and show how changes to the data or model move the scores. Evals are the referee for phases 2, 4 and 5.

## Metrics standard

Detection quality is measured per attack/fault **event**, not per point:

| Metric | Why |
|---|---|
| **eTaPR precision / recall / F1** (time-series aware, from the HAI authors) | Primary. Rewards detecting each event and penalises scattered hits. |
| Point-wise P/R/F1 | Reported for reference only. |
| Point-adjusted F1 | Reported **only** with a warning; it is known to inflate scores. Never the headline. |
| Event recall per attack type / process (P1–P4) | Shows which attacks we miss. |
| **False alarms per day** of normal operation | What operators feel. |
| **Time to detect** (median, p90 seconds from event start) | What safety feels. |
| AUROC / AUPRC of raw scores | Threshold-free view. |

- Thresholds are chosen on validation data by a documented rule (e.g. max eTaPR F1 subject to ≤ N false alarms/day) and frozen before the test run.
- Uncertainty: bootstrap 95% CIs over events (≥ 1000 resamples). Differences inside overlapping CIs are reported as "no clear difference".
- Every report compares against the **baselines** from phase 2 and against the current `evals/baselines/` champion.

## Harness

- `evals run --model <model_card> --data <manifest> --suite <name>` → `eval_report.v1` JSON + a markdown summary + plots (PR curve, per-event timeline).
- Suites: `smoke` (fixture, CI, < 60 s), `standard` (full test split), `ablation` (data and feature variants).
- **Data ablations** are first-class: e.g. drop a process's sensors, inject gaps/noise, change the missing-data policy in ingest, train on less data. The report shows the score delta per ablation. This is the "how data changes move scores" deliverable.
- **Robustness:** sensor dropout, stuck-at values, clock skew, distribution shift across HAI versions (train on one version, test on another).
- Serving parity suite (used in phase 4): same inputs through Python and `serve/infer` must produce identical alerts.
- Copilot suite (used in phase 5): explanation quality, see 05.

## Regression gate

- `evals/baselines/<suite>.json` holds the champion. CI fails if headline eTaPR F1 drops beyond its CI, or false alarms/day rise > 10%, unless the PR includes an ADR explaining the trade-off.
- Baselines are updated only by an explicit human decision (the agent asks; hooks require approval for edits there).

## Non-negotiables

- The test split never influences training, thresholds or model selection.
- Every number in a report is reproducible from its run id (git SHA, model hash, data manifest hash, seed).
- Metric code has unit tests against hand-computed examples, including the eTaPR implementation against the reference implementation's outputs.

## Definition of Done

- [ ] `evals run` works for baselines and the primary model; reports conform to `eval_report.v1`
- [ ] eTaPR, false alarms/day and time-to-detect tested against hand-worked cases
- [ ] Bootstrap CIs in every headline number
- [ ] Ablation report with at least 4 data variants and their deltas
- [ ] Cross-version robustness result (e.g. train 22.04, test 23.05)
- [ ] CI regression gate active on the `smoke` suite
