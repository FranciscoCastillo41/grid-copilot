# Eval report `hai-23.05-exam-20261219T230608Z`

Kind: exam * protocol ADR 0009 * HAI 23.05 * git `5dfefda` * parameters sha256 `45030e1a923a`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| cnn | cnn > 1.49xanchor | 0.151 (0.151) | 0.89 | yes |
| zscore | zscore > 1.03xanchor | 0.459 (0.455) | 0.89 | yes |
| iforest | iforest > 4.00xanchor | 0.000 (0.000) | 0.00 | yes |
| cascade | PCA > 0.79xanchor, confirmed by CNN > 0.50xanchor within 60 s | 0.506 (0.468) | 0.89 | yes |
| and | PCA > 0.94xanchor AND CNN > 0.65xanchor, each held 60 s | 0.436 (0.435) | 0.89 | yes |
| blend | 0.9*z(PCA) + 0.1*z(CNN) > anchor + ln 0.50 | 0.548 (0.546) | 0.89 | yes |

## Exam pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.221 [0.104, 0.341] | 13/52 | 2.22 [0.88, 3.73] | 70 [29, 121] | 188 | 4 | 0.758 |
| cnn | 0.050 [0.000, 0.124] | 4/52 | 0.95 [0.00, 2.15] | 39 [24, 123] | 101 | 1 | 0.728 |
| zscore | 0.142 [0.046, 0.246] | 9/52 | 0.95 [0.00, 1.94] | 73 [27, 110] | 125 | 0 | 0.671 |
| iforest | 0.000 [0.000, 0.000] | 0/52 | 0.00 [0.00, 0.00] | - | - | 0 | 0.635 |
| cascade | 0.092 [0.000, 0.196] | 5/52 | 1.27 [0.31, 2.39] | 30 [10, 129] | 107 | 2 | - |
| and | 0.066 [0.000, 0.157] | 4/52 | 0.32 [0.00, 0.88] | 28 [10, 75] | 62 | 0 | - |
| blend | 0.221 [0.103, 0.335] | 13/52 | 2.53 [0.97, 4.53] | 70 [29, 85] | 185 | 5 | 0.767 |

Per-process breakdown: not available (labels carry no per-process columns).

**Champion:** pca. blend does not beat PCA by the ADR 0007 rule on held-out

