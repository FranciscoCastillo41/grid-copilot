# Eval report `hai-22.04-layered-exam-20261221T160724Z`

Kind: exam * protocol ADR 0015 * HAI 22.04 * git `b076592` * parameters sha256 `a05085266c78`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| subsystem | subsystem > 0.84xanchor | 0.582 (0.552) | 0.89 | yes |
| physics | physics > 2.52xanchor | 0.219 (0.218) | 0.30 | yes |
| drift | drift > 4.13xanchor | 0.000 (0.000) | 0.00 | yes |
| layered | >= 3 of [pca, cnn, subsystem, physics, drift] > 0.71xanchor, each held 120 s | 0.473 (0.460) | 0.89 | yes |
| layered_gated | >= 2 of [pca, cnn, subsystem, physics, drift] > 1.17xanchor within 30 s, and one firing now | 0.497 (0.493) | 0.89 | yes |

## Exam pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.499 [0.382, 0.605] | 28/58 | 1.98 [0.51, 3.86] | 28 [25, 39] | 67 | 0 | 0.795 |
| subsystem | 0.509 [0.390, 0.611] | 30/58 | 3.22 [1.13, 5.79] | 28 [9, 47] | 69 | 0 | 0.752 |
| physics | 0.010 [0.000, 0.016] | 41/58 | 0.49 [0.00, 1.28] | 0 [0, 0] | 0 | 0 | 0.430 |
| drift | 0.000 [0.000, 0.000] | 2/58 | 0.00 [0.00, 0.00] | 224 [223, 224] | 224 | 0 | 0.597 |
| layered | 0.304 [0.190, 0.420] | 30/58 | 2.47 [0.83, 4.43] | 30 [25, 56] | 71 | 0 | 0.791 |
| layered_gated | 0.381 [0.264, 0.495] | 29/58 | 1.73 [0.75, 3.36] | 28 [10, 33] | 78 | 1 | 0.768 |

Per-process breakdown: not available (labels carry no per-process columns).

AUROC of a held vote is that of its unheld statistic (m-th largest layer score / anchor), not of the held alarm itself.

## Paired against the PCA reference (exam pile)

Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.

| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA | Verdict |
|---|---|---|---|---|
| subsystem | +0.010 [-0.038, +0.066] | +1.24 [+0.00, +2.85] | +2 | no clear difference |
| physics | -0.490 [-0.599, -0.379] | -1.48 [-3.43, +0.00] | +13 | lower eTaPR F1 |
| drift | -0.499 [-0.605, -0.382] | -1.98 [-3.86, -0.51] | -26 | lower eTaPR F1, fewer false alarms/day |
| layered | -0.196 [-0.335, -0.056] | +0.49 [+0.00, +1.30] | +2 | lower eTaPR F1 |
| layered_gated | -0.119 [-0.243, +0.007] | -0.25 [-1.35, +1.31] | +1 | no clear difference |

**Champion:** pca. layered_gated does not beat PCA by the ADR 0007 rule on held-out

