# Eval report `hai-21.03-loop-20261222T164654Z`

Kind: validation (challenger) * protocol ADR 0028 * HAI 21.03 * git `22149c0` * parameters sha256 `59ff94f9940a`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| loop_linear_own_history | loop_linear_own_history > 2.81xanchor | 0.543 (0.542) | 0.59 | yes |
| loop_linear_no_own_history | loop_linear_no_own_history > 1.23xanchor | 0.599 (0.595) | 0.59 | yes |
| loop_neural_own_history | loop_neural_own_history > 2.66xanchor | 0.560 (0.529) | 0.89 | yes |
| loop_neural_no_own_history | loop_neural_no_own_history > 2.26xanchor | 0.562 (0.554) | 0.89 | yes |

## Validation pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.547 [0.395, 0.684] | 16/25 | 0.56 [0.00, 1.78] | 33 [25, 47] | 80 | 1 | 0.877 |
| loop_linear_own_history | 0.543 [0.380, 0.684] | 19/25 | 1.12 [0.00, 2.81] | 20 [6, 35] | 143 | 2 | 0.926 |
| loop_linear_no_own_history | 0.599 [0.443, 0.737] | 19/25 | 1.12 [0.00, 3.57] | 25 [7, 34] | 59 | 2 | 0.877 |
| loop_neural_own_history | 0.560 [0.403, 0.694] | 18/25 | 1.12 [0.00, 2.87] | 25 [8, 35] | 59 | 2 | 0.948 |
| loop_neural_no_own_history | 0.562 [0.406, 0.697] | 17/25 | 1.12 [0.00, 3.57] | 32 [10, 40] | 90 | 2 | 0.897 |

| Candidate | P1 | P2 | P3 | multi |
|---|---|---|---|---|
| pca | 10/13 | 3/6 | 0/2 | 3/4 |
| loop_linear_own_history | 11/13 | 3/6 | 1/2 | 4/4 |
| loop_linear_no_own_history | 9/13 | 5/6 | 1/2 | 4/4 |
| loop_neural_own_history | 10/13 | 3/6 | 1/2 | 4/4 |
| loop_neural_no_own_history | 7/13 | 5/6 | 1/2 | 4/4 |

## Heldout (fifth look) pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0.00, 1.29] | 24 [20, 29] | 37 | 1 | 0.951 |
| loop_linear_own_history | 0.599 [0.446, 0.714] | 21/25 | 1.81 [0.32, 4.52] | 12 [4, 19] | 31 | 5 | 0.978 |
| loop_linear_no_own_history | 0.677 [0.530, 0.797] | 21/25 | 0.72 [0.00, 2.48] | 18 [12, 24] | 36 | 2 | 0.953 |
| loop_neural_own_history | 0.629 [0.494, 0.747] | 22/25 | 0.72 [0.00, 2.04] | 16 [11, 33] | 58 | 2 | 0.984 |
| loop_neural_no_own_history | 0.637 [0.490, 0.759] | 17/25 | 1.08 [0.00, 2.14] | 27 [16, 37] | 55 | 2 | 0.932 |

| Candidate | P1 | P2 | multi |
|---|---|---|---|
| pca | 8/10 | 4/5 | 9/10 |
| loop_linear_own_history | 9/10 | 3/5 | 9/10 |
| loop_linear_no_own_history | 7/10 | 4/5 | 10/10 |
| loop_neural_own_history | 10/10 | 3/5 | 9/10 |
| loop_neural_no_own_history | 6/10 | 3/5 | 8/10 |

## Paired against the PCA reference (validation pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| loop_linear_own_history | -0.003 [-0.073, +0.056] | +0.56 [-1.19, +2.50] | +3 | no clear difference |
| loop_linear_no_own_history | +0.052 [-0.090, +0.208] | +0.56 [+0.00, +1.78] | +3 | no clear difference |
| loop_neural_own_history | +0.013 [-0.168, +0.188] | +0.56 [-1.20, +2.61] | +2 | no clear difference |
| loop_neural_no_own_history | +0.016 [-0.137, +0.179] | +0.56 [+0.00, +1.78] | +1 | no clear difference |

## Paired against the PCA reference (heldout (fifth look) pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| loop_linear_own_history | -0.143 [-0.285, -0.031] | +1.44 [-0.28, +4.13] | +0 | lower eTaPR F1 |
| loop_linear_no_own_history | -0.066 [-0.207, +0.051] | +0.36 [-0.98, +2.23] | +0 | no clear difference |
| loop_neural_own_history | -0.114 [-0.280, +0.044] | +0.36 [-0.83, +1.85] | +1 | no clear difference |
| loop_neural_no_own_history | -0.106 [-0.249, +0.017] | +0.72 [+0.00, +1.46] | -4 | no clear difference |

## Looser scoring (reported, never selected on)

Line = 99.9% quantile of each detector's attack-free validation scores. An alarm up to 59 s after an attack still counts as catching it. False alarms/day stay strict: alarms overlapping no attack; one long alarm counts once, so read it with the share of normal time in alarm.

| Pile | Candidate | Events caught | Alarm already on at start | Median delay s | False alarms/day | Normal time in alarm |
|---|---|---|---|---|---|---|
| validation | pca | 20/25 | 0 | 26 | 5.62 | 0.4% |
| validation | loop_linear_own_history | 24/25 | 2 | 8 | 10.11 | 0.6% |
| validation | loop_linear_no_own_history | 19/25 | 0 | 28 | 1.12 | 0.3% |
| validation | loop_neural_own_history | 24/25 | 0 | 10 | 6.74 | 0.6% |
| validation | loop_neural_no_own_history | 22/25 | 0 | 15 | 5.62 | 0.5% |
| heldout (fifth look) | pca | 24/25 | 1 | 10 | 6.50 | 0.5% |
| heldout (fifth look) | loop_linear_own_history | 24/25 | 8 | 4 | 10.11 | 0.5% |
| heldout (fifth look) | loop_linear_no_own_history | 21/25 | 4 | 19 | 1.08 | 0.3% |
| heldout (fifth look) | loop_neural_own_history | 24/25 | 8 | 8 | 5.78 | 0.4% |
| heldout (fifth look) | loop_neural_no_own_history | 24/25 | 5 | 8 | 7.58 | 0.4% |

**Champion:** pca. loop_linear_no_own_history does not beat PCA by the ADR 0007 rule on held-out

