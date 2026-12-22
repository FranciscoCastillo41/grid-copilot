# Eval report `hai-21.03-lstm-20261221T215442Z`

Kind: validation (challenger) * protocol ADR 0025 * HAI 21.03 * git `d024dd4` * parameters sha256 `c27d193f2839`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| lstm_ae_small_worst_tag | lstm_ae_small_worst_tag > 1.10xanchor | 0.393 (0.392) | 0.30 | yes |
| lstm_ae_small_window_mean | lstm_ae_small_window_mean > 1.23xanchor | 0.491 (0.435) | 0.59 | yes |
| lstm_ae_large_worst_tag | lstm_ae_large_worst_tag > 1.17xanchor | 0.452 (0.426) | 0.89 | yes |
| lstm_ae_large_window_mean | lstm_ae_large_window_mean > 1.38xanchor | 0.556 (0.544) | 0.59 | yes |

## Validation pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.547 [0.395, 0.684] | 16/25 | 0.56 [0.00, 1.78] | 33 [25, 47] | 80 | 1 | 0.877 |
| lstm_ae_small_worst_tag | 0.393 [0.230, 0.539] | 13/25 | 0.56 [0.00, 1.78] | 50 [39, 71] | 98 | 1 | 0.832 |
| lstm_ae_small_window_mean | 0.491 [0.325, 0.637] | 17/25 | 1.12 [0.00, 2.84] | 52 [38, 68] | 91 | 2 | 0.877 |
| lstm_ae_large_worst_tag | 0.452 [0.283, 0.596] | 16/25 | 0.56 [0.00, 1.78] | 48 [31, 59] | 84 | 1 | 0.828 |
| lstm_ae_large_window_mean | 0.556 [0.399, 0.694] | 18/25 | 0.56 [0.00, 1.78] | 54 [35, 67] | 78 | 1 | 0.860 |

| Candidate | P1 | P2 | P3 | multi |
|---|---|---|---|---|
| pca | 10/13 | 3/6 | 0/2 | 3/4 |
| lstm_ae_small_worst_tag | 6/13 | 4/6 | 0/2 | 3/4 |
| lstm_ae_small_window_mean | 8/13 | 5/6 | 0/2 | 4/4 |
| lstm_ae_large_worst_tag | 9/13 | 4/6 | 0/2 | 3/4 |
| lstm_ae_large_window_mean | 8/13 | 6/6 | 0/2 | 4/4 |

## Heldout (fourth look) pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0.00, 1.29] | 24 [20, 29] | 37 | 1 | 0.951 |
| lstm_ae_small_worst_tag | 0.647 [0.513, 0.753] | 17/25 | 0.00 [0.00, 0.00] | 28 [21, 44] | 70 | 0 | 0.934 |
| lstm_ae_small_window_mean | 0.669 [0.523, 0.783] | 22/25 | 0.72 [0.00, 1.96] | 28 [20, 38] | 58 | 2 | 0.971 |
| lstm_ae_large_worst_tag | 0.688 [0.568, 0.787] | 20/25 | 0.36 [0.00, 1.40] | 24 [19, 36] | 63 | 1 | 0.951 |
| lstm_ae_large_window_mean | 0.700 [0.557, 0.819] | 22/25 | 0.36 [0.00, 1.24] | 24 [16, 31] | 47 | 1 | 0.978 |

| Candidate | P1 | P2 | multi |
|---|---|---|---|
| pca | 8/10 | 4/5 | 9/10 |
| lstm_ae_small_worst_tag | 6/10 | 4/5 | 7/10 |
| lstm_ae_small_window_mean | 7/10 | 5/5 | 10/10 |
| lstm_ae_large_worst_tag | 7/10 | 4/5 | 9/10 |
| lstm_ae_large_window_mean | 7/10 | 5/5 | 10/10 |

## Paired against the PCA reference (validation pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| lstm_ae_small_worst_tag | -0.154 [-0.296, -0.021] | +0.00 [+0.00, +0.00] | -3 | lower eTaPR F1 |
| lstm_ae_small_window_mean | -0.056 [-0.192, +0.076] | +0.56 [+0.00, +1.82] | +1 | no clear difference |
| lstm_ae_large_worst_tag | -0.095 [-0.219, +0.016] | +0.00 [+0.00, +0.00] | +0 | no clear difference |
| lstm_ae_large_window_mean | +0.010 [-0.137, +0.157] | +0.00 [+0.00, +0.00] | +2 | no clear difference |

## Paired against the PCA reference (heldout (fourth look) pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| lstm_ae_small_worst_tag | -0.096 [-0.212, -0.009] | -0.36 [-1.29, +0.00] | -4 | lower eTaPR F1 |
| lstm_ae_small_window_mean | -0.074 [-0.227, +0.050] | +0.36 [-0.85, +1.73] | +1 | no clear difference |
| lstm_ae_large_worst_tag | -0.054 [-0.160, +0.027] | +0.00 [-1.12, +1.09] | -1 | no clear difference |
| lstm_ae_large_window_mean | -0.042 [-0.199, +0.094] | +0.00 [-1.07, +1.03] | +1 | no clear difference |

## Looser scoring (reported, never selected on)

Line = 99.5% quantile of each detector's attack-free validation scores. An alarm up to 59 s after an attack still counts as catching it. False alarms/day stay strict: alarms overlapping no attack; one long alarm counts once, so read it with the share of normal time in alarm.

| Pile | Candidate | Events caught | Alarm already on at start | Median delay s | False alarms/day | Normal time in alarm |
|---|---|---|---|---|---|---|
| validation | pca | 23/25 | 0 | 19 | 20.79 | 1.0% |
| validation | lstm_ae_small_worst_tag | 24/25 | 0 | 26 | 28.65 | 0.9% |
| validation | lstm_ae_small_window_mean | 21/25 | 0 | 31 | 11.24 | 1.1% |
| validation | lstm_ae_large_worst_tag | 20/25 | 0 | 36 | 25.84 | 0.7% |
| validation | lstm_ae_large_window_mean | 19/25 | 0 | 48 | 11.80 | 0.8% |
| heldout (fourth look) | pca | 25/25 | 6 | 6 | 27.08 | 1.1% |
| heldout (fourth look) | lstm_ae_small_worst_tag | 25/25 | 3 | 7 | 13.72 | 0.6% |
| heldout (fourth look) | lstm_ae_small_window_mean | 25/25 | 0 | 17 | 9.75 | 1.1% |
| heldout (fourth look) | lstm_ae_large_worst_tag | 23/25 | 0 | 20 | 4.33 | 0.2% |
| heldout (fourth look) | lstm_ae_large_window_mean | 24/25 | 0 | 22 | 0.72 | 0.4% |

**Champion:** pca. lstm_ae_large_window_mean does not beat PCA by the ADR 0007 rule on held-out

