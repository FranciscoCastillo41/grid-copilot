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
| **HAI 23.05 final exam** (never seen; test1 + test2) | **13/52 (25%)** | **2.22** [0.88–3.73] | **70 s** [29–121] (p90 188 s) | 0.221 [0.104–0.341] |

"Catches 84% of attacks at 0.36 false alarms a day, median 24 s to detect" holds for held-out 21.03. Those files
were scored once in aggregate in Phase 2 (fixed thresholds, nothing tuned on them), so the clean number is the
23.05 exam, which retrains on 23.05 and applies the frozen rule unchanged.

**The frozen rule does not transfer.** On 23.05, retrained the same way and scored once (run
`hai-23.05-exam-20261219T230608Z`, git `5dfefda`, report
[`evals/results/hai-23.05-exam.md`](../evals/results/hai-23.05-exam.md)), PCA catches a quarter of the attacks at
about six times the false-alarm rate and three times the detection time it showed on 21.03. Every candidate drops
the same way (best F1 0.221, PCA and blend tied; AUROC 0.64–0.77), so the gap is the dataset shift (86 tags against
79, different attacks), not one detector. The likely weak link is the anchor-relative alarm line chosen on 21.03, as it was
the one thing not re-fit on 23.05. This is the number to quote. (The ADR 0012 study [below](#hai-2305-recalibrated-not-the-exam)
later tested that suspect: re-fitting the line cut false alarms but did not raise F1, so the line is not the main cause.)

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

**The Isolation Forest row says nothing about Isolation Forest** (added 2026-12-22). Its score cannot exceed 1, and
4.0 × its 21.03 anchor (0.571) is 2.29, so this line can never be reached. No line on the grid beat F1 0 on validation,
and the tie went to the highest one. Its 0 attacks and 0.00 false alarms a day here and on the 23.05 exam follow from
that. Compare its AUROC in the reports instead.

**Read false alarms/day with the time spent in alarm** (added 2026-12-22). A false alarm is an alarm that touches no
attack, so an alarm that never ends touches them all and counts as none. In the recalibration report
[`hai-23.05-recal.md`](../evals/results/hai-23.05-recal.md), Isolation Forest at "n=0 FA feedback" shows 52/52 caught at
0.00 a day because it was in alarm for 100% of normal time. eTaPR F1, the headline score, gives it 0.000. PCA was in alarm for 0.2% of
normal time on the 23.05 exam. Reports made from now on print this share.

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
  Mac/Linux gap is not explained by small score noise; the 5-seed study below shows it is training variance.

## CNN seed study (validation pile only)

Run `hai-21.03-seeds-20261219T224413Z` (`just eval-seeds`), same Linux machine, same config, only the seed changes.
Source: [`evals/results/hai-21.03-seeds.json`](../evals/results/hai-21.03-seeds.json).

| Seed | Point | Anchor | Caught /25 | FA/day | Median TTD s | eTaPR F1 | AUROC |
|---|---|---|---|---|---|---|---|
| 7 | phase2 k=1 | 44.3 | 9 | 5.62 | 47 | 0.218 | 0.881 |
| 7 | frozen | 44.3 | 8 | 1.69 | 59 | 0.151 | 0.881 |
| 8 | phase2 k=1 | 51.6 | 12 | 1.69 | 37 | 0.234 | 0.877 |
| 8 | frozen | 51.6 | 8 | 0.00 | 60 | 0.231 | 0.877 |
| 9 | phase2 k=1 | 48.7 | 9 | 3.93 | 47 | 0.303 | 0.885 |
| 9 | frozen | 48.7 | 8 | 3.37 | 60 | 0.267 | 0.885 |
| 10 | phase2 k=1 | 50.8 | 9 | 2.25 | 47 | 0.193 | 0.883 |
| 10 | frozen | 50.8 | 8 | 0.00 | 60 | 0.153 | 0.883 |
| 11 | phase2 k=1 | 47.9 | 10 | 3.37 | 50 | 0.221 | 0.882 |
| 11 | frozen | 47.9 | 7 | 1.12 | 47 | 0.155 | 0.882 |

- **Seed 7 reproduces the validation run exactly** (same anchor 44.29, same 8/25 at 1.69 FA/day), so runs on one
  machine are deterministic.
- **Training variance alone moves the CNN's alarm metrics as much as Mac vs Linux did.** At the Phase 2 point,
  false alarms/day range 1.69–5.62 across seeds and median detection 37–50 s, while AUROC stays within
  0.877–0.885. The Mac/Linux pair (3.08 vs 4.40 FA/day, 46 vs 21 s, AUROC 0.917 vs 0.915, on all five test files)
  fits the same pattern: different float kernels act like a different seed. Not a platform bug.
- **The frozen line (1.49 × anchor) is calmer but not stable either:** 0–3.37 FA/day across seeds. Anchoring to
  the train tail does not remove it, because seeds differ in *which* normal seconds spike, not only in scale.
- Consequence: any CNN number is reported as a spread over seeds, never one run. The PCA champion has no seed
  (deterministic SVD), which is one more reason it stays champion.

<!-- recal:start -->
## HAI 23.05 recalibrated (not the exam)

Follow-up study, [ADR 0012](adr/0012-per-site-recalibration-study.md), run `hai-23.05-recal-20261220T012743Z`, git `c9e2c05`, report [`evals/results/hai-23.05-recal.md`](../evals/results/hai-23.05-recal.md). The exam row above is unchanged. Each 23.05 test file calibrates the alarm line and the other file scores it; `n` is how many labelled attacks calibration saw. `n=0 exam rule` reproduces the exam rule on the same piles.

| Point (PCA, cross-fitted, both 23.05 test files) | Attacks caught | False alarms/day | Median time to detect | eTaPR F1 |
|---|---|---|---|---|
| 23.05 recalibrated (not the exam), n=all | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] s | 0.202 [0.085, 0.308] |
| 23.05 recalibrated (not the exam), n=3 | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] s | 0.201 [0.085, 0.306] |
| 23.05 recalibrated (not the exam), n=1 | 0/52 | 0.00 [0.00, 0.00] | - s | 0.000 [0.000, 0.000] |
| 23.05 recalibrated (not the exam), n=0 FA feedback | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] s | 0.202 [0.085, 0.308] |
| 23.05 recalibrated (not the exam), n=0 site anchor | 9/52 | 1.27 [0.00, 2.77] | 31 [25, 80] s | 0.205 [0.085, 0.312] |
| 23.05 recalibrated (not the exam), n=0 exam rule | 13/52 | 2.22 [0.86, 3.83] | 70 [30, 121] s | 0.221 [0.094, 0.340] |
<!-- recal:end -->
