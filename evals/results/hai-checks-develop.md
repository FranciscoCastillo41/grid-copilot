# Control checks, development run `hai-checks-develop-20261222T215722Z`

ADR 0029. **These attacks were used to design and tune the checks**, so the numbers flatter them. PCA's line was not tuned on 22.04. Line 2.5 x the largest normal error, held 30 s.

## HAI 22.04

| Detector | Caught | False alarms/day | Median delay | eTaPR F1 |
|---|---|---|---|---|
| Control checks | 41/58 | 0.00 [0.00, 0.00] | 18 s | 0.721 [0.636, 0.792] |
| PCA | 28/58 | 1.98 [0.51, 3.86] | 28 s | 0.499 [0.382, 0.605] |

Paired difference in eTaPR F1: +0.221 [+0.094, +0.354].

Caught only by an alarm still held from before the attack: 0.

First loop named was one that had been tampered with: 40/41 caught attacks (always naming P1-PC: 15/41).

## HAI 21.03

| Detector | Caught | False alarms/day | Median delay | eTaPR F1 |
|---|---|---|---|---|
| Control checks | 49/50 | 0.44 [0.00, 1.18] | 4 s | 0.833 [0.765, 0.889] |
| PCA | 37/50 | 0.44 [0.00, 1.18] | 27 s | 0.652 [0.563, 0.731] |

Paired difference in eTaPR F1: +0.180 [+0.094, +0.281].

Caught only by an alarm still held from before the attack: 0.

First loop named was one that had been tampered with: 43/49 caught attacks (always naming P2-SC: 22/49).
