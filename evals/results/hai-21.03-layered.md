# Eval report `hai-21.03-layered-20261220T005004Z`

Kind: validation (layered) * protocol ADR 0013 * HAI 21.03 * git `76ae5b5` * parameters sha256 `eaafae909dfe`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| subsystem | subsystem > 0.84xanchor | 0.582 (0.552) | 0.89 | yes |
| physics | physics > 2.52xanchor | 0.219 (0.218) | 0.30 | yes |
| drift | drift > 4.13xanchor | 0.000 (0.000) | 0.00 | yes |
| layered | >= 3 of [pca, cnn, subsystem, physics, drift] > 0.71xanchor, each held 120 s | 0.473 (0.460) | 0.89 | yes |

## Validation pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.547 [0.395, 0.684] | 16/25 | 0.56 [0.00, 1.78] | 33 [25, 47] | 80 | 1 | 0.877 |
| subsystem | 0.582 [0.438, 0.703] | 18/25 | 1.12 [0.00, 2.91] | 36 [29, 50] | 99 | 2 | 0.823 |
| physics | 0.219 [0.050, 0.364] | 6/25 | 0.00 [0.00, 0.00] | 44 [30, 114] | 114 | 0 | 0.776 |
| drift | 0.000 [0.000, 0.000] | 4/25 | 0.00 [0.00, 1.90] | 130 [62, 268] | 242 | 0 | 0.624 |
| layered | 0.473 [0.286, 0.634] | 17/25 | 0.56 [0.00, 1.86] | 33 [25, 39] | 78 | 1 | 0.889 |

| Candidate | P1 | P2 | P3 | multi |
|---|---|---|---|---|
| pca | 10/13 | 3/6 | 0/2 | 3/4 |
| subsystem | 10/13 | 4/6 | 1/2 | 3/4 |
| physics | 4/13 | 0/6 | 0/2 | 2/4 |
| drift | 1/13 | 3/6 | 0/2 | 0/4 |
| layered | 10/13 | 4/6 | 0/2 | 3/4 |

## Heldout pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0.00, 1.29] | 24 [20, 29] | 37 | 1 | 0.951 |
| subsystem | 0.748 [0.657, 0.822] | 21/25 | 0.72 [0.00, 2.09] | 24 [21, 35] | 37 | 2 | 0.897 |
| physics | 0.209 [0.054, 0.355] | 7/25 | 0.72 [0.00, 2.04] | 29 [19, 106] | 123 | 2 | 0.838 |
| drift | 0.000 [0.000, 0.000] | 7/25 | 0.00 [0.00, 1.47] | 65 [50, 156] | 146 | 0 | 0.809 |
| layered | 0.476 [0.292, 0.643] | 23/25 | 1.08 [0.00, 2.96] | 22 [19, 28] | 44 | 1 | 0.964 |

| Candidate | P1 | P2 | multi |
|---|---|---|---|
| pca | 8/10 | 4/5 | 9/10 |
| subsystem | 8/10 | 4/5 | 9/10 |
| physics | 4/10 | 0/5 | 3/10 |
| drift | 1/10 | 3/5 | 3/10 |
| layered | 9/10 | 4/5 | 10/10 |

## Paired against the PCA reference (validation pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| subsystem | +0.035 [-0.016, +0.117] | +0.56 [+0.00, +1.92] | +2 | no clear difference |
| physics | -0.327 [-0.477, -0.178] | -0.56 [-1.78, +0.00] | -10 | lower eTaPR F1 |
| drift | -0.547 [-0.684, -0.395] | -0.56 [-1.61, +1.78] | -12 | lower eTaPR F1 |
| layered | -0.074 [-0.230, +0.074] | +0.00 [-1.63, +1.70] | +1 | no clear difference |

## Paired against the PCA reference (heldout pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| subsystem | +0.006 [-0.010, +0.033] | +0.36 [+0.00, +1.38] | +0 | no clear difference |
| physics | -0.534 [-0.698, -0.365] | +0.36 [-0.83, +1.85] | -14 | lower eTaPR F1 |
| drift | -0.743 [-0.818, -0.651] | -0.36 [-1.09, +1.27] | -14 | lower eTaPR F1 |
| layered | -0.267 [-0.460, -0.081] | +0.72 [-0.78, +2.66] | +2 | lower eTaPR F1 |

**Champion:** pca. layered does not beat PCA by the ADR 0007 rule on held-out

