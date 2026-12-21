# Eval report `hai-21.03-graph-20261221T163735Z`

Kind: validation (graph) * protocol ADR 0016 * HAI 21.03 * git `8fe2730` * parameters sha256 `5188da1d7af1`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| graph | graph > 2.66xanchor | 0.228 (0.223) | 0.30 | yes |

## Validation pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.547 [0.395, 0.684] | 16/25 | 0.56 [0.00, 1.78] | 33 [25, 47] | 80 | 1 | 0.877 |
| graph | 0.228 [0.063, 0.376] | 10/25 | 0.56 [0.00, 1.81] | 40 [27, 73] | 94 | 1 | 0.891 |

| Candidate | P1 | P2 | P3 | multi |
|---|---|---|---|---|
| pca | 10/13 | 3/6 | 0/2 | 3/4 |
| graph | 6/13 | 1/6 | 0/2 | 3/4 |

## Heldout (third look) pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0.00, 1.29] | 24 [20, 29] | 37 | 1 | 0.951 |
| graph | 0.216 [0.065, 0.372] | 14/25 | 1.08 [0.00, 2.66] | 22 [12, 64] | 87 | 3 | 0.949 |

| Candidate | P1 | P2 | multi |
|---|---|---|---|
| pca | 8/10 | 4/5 | 9/10 |
| graph | 8/10 | 2/5 | 4/10 |

## Paired against the PCA reference (validation pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| graph | -0.318 [-0.516, -0.142] | +0.00 [-1.54, +1.69] | -6 | lower eTaPR F1 |

## Paired against the PCA reference (heldout (third look) pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| graph | -0.526 [-0.668, -0.381] | +0.72 [-0.52, +2.47] | -7 | lower eTaPR F1 |

## Localisation of graph (reported, never selected on)

Caught events whose first alarm second points at one of the event's labelled processes, beside always naming the most-attacked process.

| Pile | Caught events | Right process | Always naming the most-attacked |
|---|---|---|---|
| validation | 10 | 10 | 9 (P1) |
| heldout (third look) | 14 | 14 | 12 (P1) |

**Champion:** pca. graph does not beat PCA by the ADR 0007 rule on held-out

