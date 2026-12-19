# Phase 3 scorecard

Protocol: [ADR 0009](adr/0009-phase3-evaluation-protocol.md), written and committed (`6955e44`) before any result.
Every rule was chosen on labelled validation (HAI 21.03 test2 + test4, 25 attacks), frozen (parameters sha256
`45030e1a…`), and only then scored on held-out data. Intervals are 95% bootstrap CIs over attack events (2000
resamples). False alarms/day are strict: any alarm touching no attack counts, including one that starts just after
an attack ends.

## Headline (champion: PCA, alarm line 0.79 × its 1-FA/day train-tail anchor)

| Pile | Attacks caught | False alarms/day | Median time to detect | eTaPR F1 |
|---|---|---|---|---|
| HAI 21.03 held-out (test1, 3, 5; 2.8 normal days) | **21/25 (84%)** [68–96%] | **0.36** [0–1.29] | **24 s** [20–29] (p90 37 s) | 0.743 [0.651–0.818] |
| **HAI 23.05 final exam** (never seen) | *pending: `just final-exam` on the Mac* | | | |

"Catches 84% of attacks at 0.36 false alarms a day, median 24 s to detect" holds for held-out 21.03. Those files
were scored once in aggregate in Phase 2 (fixed thresholds, nothing tuned on them), so the clean number is the
23.05 exam, which retrains on 23.05 and applies the frozen rule unchanged.

## All candidates on held-out 21.03

Source: [`evals/results/hai-21.03-validation.md`](../evals/results/hai-21.03-validation.md), run
`hai-21.03-20261219T222456Z`, git `e0e5833`.

| Candidate (frozen rule) | eTaPR F1 | Caught | FA/day | Median TTD |
|---|---|---|---|---|
| **PCA** > 0.79 × anchor | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0, 1.29] | 24 s |
| z-score > 1.03 × anchor | 0.747 [0.639, 0.830] | 22/25 | 1.08 [0, 2.94] | 15 s |
| CNN > 1.49 × anchor | 0.385 [0.214, 0.524] | 11/25 | 4.33 [2.53, 6.53] | 36 s |
| Cascade: PCA 0.79, CNN confirm 0.50, W 60 s | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0, 1.29] | 24 s |
| AND: PCA 0.94, CNN 0.65, held 60 s | 0.628 [0.487, 0.742] | 21/25 | 0.36 [0, 1.29] | 27 s |
| Blend 0.9 PCA + 0.1 CNN, ln 0.5 | 0.760 [0.666, 0.837] | 21/25 | 0.72 [0, 1.97] | 24 s |
| Isolation Forest > 4.0 × anchor | 0.000 | 0/25 | 0.00 | – |

## What this says

- **The hybrid does not earn its keep yet.** The best fusion on validation (blend) overlaps PCA's F1 interval and
  doubles its false alarms, so by ADR 0007's rule PCA stays champion. The cascade's best confirm line is the lowest
  on the grid, i.e. the CNN confirms almost every PCA alarm: on 21.03 it adds explanation (per-tag residuals), not
  filtering. It stays the serving design for Phase 4 because it costs nothing in detection.
- **The CNN alone is the weakest real detector at a fixed alarm budget** (11/25 at 4.3 FA/day on held-out) despite
  the best AUROC (0.959): it ranks seconds well but its normal-time spikes force a high line.
- **z-score matches PCA on F1** with 3× the false alarms; on validation it catches every P2 attack PCA misses.
- **P3-only attacks (2 in validation) are missed by every detector.** No P3-only attack is in held-out.
- **Cross-platform drift (Mac 3.08 vs Linux 4.40 FA/day for the Phase 2 CNN):** 1–5% noise on CNN scores moves its
  anchor 1–9% but leaves the frozen rules' results nearly unchanged (`report.md`, knife-edge table), so the
  Mac/Linux gap is not explained by small score noise. The 5-seed study below tests whether it is training variance.

## CNN seed study (validation pile only)

*Running; results land in `evals/results/hai-21.03-seeds.json`.*
