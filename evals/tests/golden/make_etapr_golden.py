"""Regenerate `etapr_reference.json` from the reference eTaPR implementation.

Not run by the test suite (the reference is not a dependency). To regenerate:

    curl the files eTaPR_pkg/{__init__,etapr,tapr}.py and eTaPR_pkg/DataManage/{__init__,Range,File_IO}.py
    from https://raw.githubusercontent.com/saurf4ng/eTaPR/af9e7aed35cfd160cbe0d04c8ec4c102502cb677/
    into <ref_dir>, then:  python3 -I make_etapr_golden.py <ref_dir> > etapr_reference.json

Only numpy is needed; the reference's plotting module (OpenCV) is stubbed out.
"""

import json
import random
import sys
import types

ref_dir = sys.argv[1]
sys.path.insert(0, ref_dir)
sys.modules["eTaPR_pkg.DataManage.Time_Plot"] = types.ModuleType("Time_Plot")
from eTaPR_pkg import etapr  # noqa: E402

PARAMS = [(0.5, 0.1, 0.0), (0.5, 0.1, 0.3), (0.7, 0.3, 0.0), (0.3, 0.05, 1.0)]


def random_stream(rng: random.Random, n: int, p_on: float, p_off: float) -> list[int]:
    out, on = [], False
    for _ in range(n):
        on = (rng.random() < p_on) if not on else (rng.random() >= p_off)
        out.append(1 if on else 0)
    return out


def case(labels: list[int], alarms: list[int], theta_p: float, theta_r: float, delta: float) -> dict:
    r = etapr.evaluate_w_streams(labels, alarms, theta_p=theta_p, theta_r=theta_r, delta=delta)
    return {
        "labels": labels,
        "alarms": alarms,
        "theta_p": theta_p,
        "theta_r": theta_r,
        "delta": delta,
        "eTaP": r["eTaP"],
        "eTaR": r["eTaR"],
        "eTaPd": r["eTaPd"],
        "eTaRd": r["eTaRd"],
        "f1": r["f1"],
        "n_false": r["N False Alarm"],
    }


rng = random.Random(7)
cases = []
# Hand-shaped cases: exact hit, partial hit, late alarm, long alarm spanning two anomalies, scattered hits.
hand = [
    ([0] * 5 + [1] * 10 + [0] * 5, [0] * 5 + [1] * 10 + [0] * 5),
    ([0] * 5 + [1] * 10 + [0] * 5, [0] * 12 + [1] * 8),
    ([0] * 5 + [1] * 10 + [0] * 25, [0] * 14 + [1] * 20 + [0] * 6),
    ([0] * 3 + [1] * 5 + [0] * 4 + [1] * 5 + [0] * 3, [0] * 2 + [1] * 17 + [0]),
    ([0] * 3 + [1] * 30 + [0] * 7, [0, 1] * 20),
]
for labels, alarms in hand:
    for p in PARAMS:
        cases.append(case(labels, alarms, *p))
while len(cases) < 220:
    n = rng.randint(30, 400)
    labels = random_stream(rng, n, 0.02, 0.05)
    alarms = random_stream(rng, n, rng.choice([0.01, 0.03, 0.1]), rng.choice([0.05, 0.2, 0.5]))
    if 1 not in labels or 1 not in alarms:
        continue
    cases.append(case(labels, alarms, *rng.choice(PARAMS)))
json.dump({"reference": "saurf4ng/eTaPR@af9e7ae", "cases": cases}, sys.stdout)
