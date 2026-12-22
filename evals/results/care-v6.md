# Real wind turbines (ADR 0026): `care-v6-20261222T035849Z`

Git `709b893cdad540fc6105a1a6e16d7df422c65360`, dirty: False.
Data: CARE to Compare v6 (Gück et al.), CC BY-SA 4.0.

## Held-out farms, pooled

| Rule | Detector | Faults caught (already on) | Normal windows alarmed (already on) | Gap (95% CI) | False alarms / turbine / 30 days | Median warning | CARE |
|---|---|---|---|---|---|---|---|
| as shipped | pca | 33/33 (14) | 40/40 (12) | +0.00 [+0.00, +0.00] | 52.37 | 19.0 days | 0.36 |
| as shipped | zscore | 31/33 (6) | 40/40 (10) | -0.06 [-0.15, +0.00] | 21.23 | 18.2 days | 0.53 |
| as shipped | iforest | 0/33 (0) | 0/40 (0) | +0.00 [+0.00, +0.00] | 0.00 | - | 0.00 |
| retimed | pca | 27/33 (3) | 27/40 (3) | +0.14 [-0.08, +0.37] | 1.66 | 16.8 days | 0.62 |
| retimed | zscore | 31/33 (8) | 35/40 (13) | +0.06 [-0.10, +0.23] | 2.26 | 16.2 days | 0.41 |
| retimed | iforest | 12/33 (1) | 16/40 (1) | -0.04 [-0.27, +0.22] | 1.02 | 12.6 days | 0.52 |

## Farm B

| Rule | Detector | Faults caught (already on) | Normal windows alarmed (already on) | Gap (95% CI) | False alarms / turbine / 30 days | Median warning | CARE |
|---|---|---|---|---|---|---|---|
| as shipped | pca | 6/6 (1) | 9/9 (1) | +0.00 [+0.00, +0.00] | 65.94 | 36.2 days | 0.62 |
| as shipped | zscore | 6/6 (0) | 9/9 (2) | +0.00 [+0.00, +0.00] | 24.40 | 31.7 days | 0.57 |
| as shipped | iforest | 0/6 (0) | 0/9 (0) | +0.00 [+0.00, +0.00] | 0.00 | - | 0.00 |
| retimed | pca | 6/6 (0) | 5/9 (0) | +0.44 [+0.11, +0.78] | 1.32 | 35.2 days | 0.69 |
| retimed | zscore | 6/6 (1) | 9/9 (1) | +0.00 [+0.00, +0.00] | 2.77 | 30.6 days | 0.55 |
| retimed | iforest | 1/6 (0) | 0/9 (0) | +0.17 [+0.00, +0.50] | 0.13 | 13.2 days | 0.52 |

## Farm C

| Rule | Detector | Faults caught (already on) | Normal windows alarmed (already on) | Gap (95% CI) | False alarms / turbine / 30 days | Median warning | CARE |
|---|---|---|---|---|---|---|---|
| as shipped | pca | 27/27 (13) | 31/31 (11) | +0.00 [+0.00, +0.00] | 46.94 | 15.0 days | 0.31 |
| as shipped | zscore | 25/27 (6) | 31/31 (8) | -0.07 [-0.18, +0.00] | 19.96 | 15.0 days | 0.52 |
| as shipped | iforest | 0/27 (0) | 0/31 (0) | +0.00 [+0.00, +0.00] | 0.00 | - | 0.00 |
| retimed | pca | 21/27 (3) | 22/31 (3) | +0.07 [-0.19, +0.32] | 1.80 | 16.3 days | 0.60 |
| retimed | zscore | 25/27 (7) | 26/31 (12) | +0.09 [-0.13, +0.29] | 2.06 | 14.5 days | 0.35 |
| retimed | iforest | 11/27 (1) | 16/31 (1) | -0.11 [-0.40, +0.20] | 1.37 | 12.1 days | 0.52 |

## Development farm (k chosen here)

| Rule | Detector | Faults caught (already on) | Normal windows alarmed (already on) | Gap (95% CI) | False alarms / turbine / 30 days | Median warning | CARE |
|---|---|---|---|---|---|---|---|
| as shipped | pca | 12/12 (1) | 10/10 (2) | +0.00 [+0.00, +0.00] | 86.08 | 6.8 days | 0.53 |
| as shipped | zscore | 12/12 (0) | 10/10 (0) | +0.00 [+0.00, +0.00] | 23.52 | 6.1 days | 0.59 |
| as shipped | iforest | 0/12 (0) | 0/10 (0) | +0.00 [+0.00, +0.00] | 0.00 | - | 0.00 |
| retimed | pca | 4/12 (0) | 0/10 (0) | +0.33 [+0.00, +0.80] | 0.00 | 6.1 days | 0.60 |
| retimed | zscore | 5/12 (1) | 2/10 (0) | +0.22 [-0.33, +0.55] | 0.60 | 7.0 days | 0.60 |
| retimed | iforest | 2/12 (0) | 1/10 (0) | +0.07 [-0.25, +0.31] | 0.15 | 9.1 days | 0.53 |
