# Control checks on HAI 23.05, `hai-checks-20261222T220253Z`

ADR 0029. Line 2.5 x the largest normal error, held 30 s, both frozen by `hai-checks-develop-20261222T215722Z`.

| Detector | Caught | False alarms/day | Median delay | eTaPR F1 |
|---|---|---|---|---|
| Control checks | 34/52 | 0.63 [0.00, 1.69] | 8 s | 0.693 [0.587, 0.777] |
| PCA | 13/52 | 2.22 [0.88, 3.73] | 70 s | 0.221 [0.104, 0.341] |

Paired difference in eTaPR F1: +0.472 [+0.344, +0.603].

Caught only by an alarm still held from before the attack: 0.

## Goals set before the run

- Met: caught at least 26.
- Met: at most 1 false alarms a day.
- Met: clearly beats PCA on eTaPR F1.

## Every attack

| # | File | Start (s) | Length (s) | PCA | Checks | Delay (s) | Named loop | Check |
|---|---|---|---|---|---|---|---|---|
| 1 | test1 | 1503 | 238 | caught | caught | 22 | P1-PC | pressure command |
| 2 | test1 | 5700 | 199 | caught | caught | 17 | P1-PC | pressure command |
| 3 | test1 | 9136 | 157 | caught | caught | 6 | P1-PC | pressure command |
| 4 | test1 | 12063 | 165 | missed | caught | 17 | P1-PC | pressure command |
| 5 | test1 | 16980 | 162 | missed | caught | 2 | P1-PC | pressure command |
| 6 | test1 | 20160 | 198 | missed | caught | 23 | P1-PC | pressure command |
| 7 | test1 | 24420 | 605 | caught | caught | 3 | P1-PC | pressure command |
| 8 | test1 | 27314 | 97 | missed | caught | 6 | P1-FC | flow command |
| 9 | test1 | 30303 | 131 | missed | caught | 16 | P1-FC | flow command |
| 10 | test1 | 34448 | 56 | missed | caught | 2 | P1-FC | flow command |
| 11 | test1 | 37263 | 132 | missed | caught | 7 | P1-FC | flow command |
| 12 | test1 | 41162 | 79 | missed | caught | 14 | P1-FC | flow command |
| 13 | test1 | 45781 | 134 | caught | caught | 19 | P1-FC | flow command |
| 14 | test1 | 49207 | 628 | missed | caught | 8 | P1-FC | flow command |
| 15 | test2 | 5225 | 133 | caught | caught | 9 | P1-LC | level command |
| 16 | test2 | 13021 | 132 | caught | caught | 12 | P1-LC | level command |
| 17 | test2 | 15662 | 69 | missed | caught | 9 | P1-LC | level command |
| 18 | test2 | 20761 | 123 | missed | caught | 6 | P1-LC | level command |
| 19 | test2 | 22864 | 86 | caught | caught | 1 | P1-LC | level command |
| 20 | test2 | 30960 | 197 | caught | caught | 24 | P1-PC | pressure command |
| 21 | test2 | 34923 | 615 | missed | caught | 7 | P1-LC | level command |
| 22 | test2 | 38161 | 134 | missed | caught | 7 | P1-LC | level command |
| 23 | test2 | 41704 | 86 | missed | missed | - | - | - |
| 24 | test2 | 44704 | 89 | missed | missed | - | - | - |
| 25 | test2 | 49624 | 205 | missed | missed | - | - | - |
| 26 | test2 | 51903 | 128 | missed | missed | - | - | - |
| 27 | test2 | 54780 | 540 | missed | missed | - | - | - |
| 28 | test2 | 63243 | 62 | missed | missed | - | - | - |
| 29 | test2 | 65763 | 148 | missed | missed | - | - | - |
| 30 | test2 | 70802 | 96 | missed | missed | - | - | - |
| 31 | test2 | 72722 | 506 | missed | missed | - | - | - |
| 32 | test2 | 81660 | 215 | missed | caught | 3 | P1-PC | pressure command |
| 33 | test2 | 85083 | 132 | missed | caught | 4 | P1-FC | flow command |
| 34 | test2 | 136082 | 132 | missed | missed | - | - | - |
| 35 | test2 | 140331 | 83 | missed | missed | - | - | - |
| 36 | test2 | 145219 | 212 | missed | missed | - | - | - |
| 37 | test2 | 149889 | 80 | missed | missed | - | - | - |
| 38 | test2 | 153905 | 108 | caught | caught | 48 | P1-LC | level command |
| 39 | test2 | 156060 | 61 | caught | caught | 7 | P1-LC | level command |
| 40 | test2 | 160328 | 119 | missed | caught | 4 | P1-FC | flow command |
| 41 | test2 | 164461 | 133 | missed | caught | 18 | P1-FC | flow command |
| 42 | test2 | 170100 | 156 | missed | caught | 24 | P1-PC | pressure command |
| 43 | test2 | 177783 | 116 | missed | caught | 61 | P1-PC | pressure command |
| 44 | test2 | 182580 | 155 | missed | caught | 14 | P1-PC | pressure command |
| 45 | test2 | 189240 | 96 | missed | caught | 22 | P1-FC | flow command |
| 46 | test2 | 191641 | 154 | caught | missed | - | - | - |
| 47 | test2 | 197160 | 2052 | caught | caught | 8 | P1-LC | level command |
| 48 | test2 | 203040 | 530 | missed | missed | - | - | - |
| 49 | test2 | 206852 | 87 | missed | missed | - | - | - |
| 50 | test2 | 210839 | 120 | missed | missed | - | - | - |
| 51 | test2 | 224279 | 190 | missed | caught | 4 | P1-PC | pressure command |
| 52 | test2 | 226259 | 123 | missed | missed | - | - | - |
