# Status

Parked on 2026-12-23, in a working state. What is next, and every open item, is in [`ROADMAP.md`](ROADMAP.md). Keep this under 25 lines: the
session hook loads only the first 25. No part has passed its full Definition of Done yet (`/phase-gate`).

| Part | State (2026-12-22) | Evidence |
|---|---|---|
| 1 Data pipeline | Built; `hai-replay` open | `ingest/README.md`, ADR 0002–0005, 0008 |
| 2 Models | **Control checks (20 expected values from the plant's documented loops) beat PCA** on 23.05: 34/52 attacks against 13, 0.63 false alarms a day against 2.22, right loop named every time. Blind to attacks on cooling, heating or the turbine alone (0 of 15). CNN, votes, graph, LSTM and the first loop model did not beat PCA | `model/README.md`, ADR 0029; 0006, 0013, 0015, 0016, 0025, 0028 |
| 3 Evals | Harness and exams done; CI regression gate open | ADR 0009, 0012, table below |
| Real machines | Wind turbines. The HAI detector does not separate faulty from healthy ones (73 datasets: alarms before 27/33 faults, on 27/40 healthy). Comparing each turbine with its siblings cuts healthy time in alarm from 39% to 3% over 4.5 years and catches 55/112 faults we added; no sign yet that it warns of real stops | `evals/results/care-v6.md`, `evals/results/hot-v2.md`, ADR 0026, 0027 |
| 4 Serving | Go alert service built; runs the control checks and matches Python on all 11 HAI test files; `docker compose up` run on the Mac; serves recent readings for charts | `serve/PARITY.md`, `serve/BENCHMARKS.md`, ADR 0011, 0018, 0024, 0030 |
| 5 Copilot | Agent, 60-incident test set and red team built; blind red-team round: 51 of 155 attacks on the checker got through, 0 of 66 planted instructions. **On Claude it fails its gate**: 24 of 60 alarms fell back, 28 of 36 explained causes right, p90 21.9 s, $0.031 an alarm. Judge not calibrated yet | `copilot/README.md`, `evals/results/copilot/`, `evals/results/redteam/`, ADR 0019, 0023 |
| 6 Business case | Generated from the eval reports; the base case loses money, break-even points named | `business/`, ADR 0021 |
| Dashboard | Alarm feed, incident, copilot panel, similar incidents, verdict, resolve, trend charts, a view of any one tag, the plant diagram, shift handover and the [public replay](https://franciscocastillo41.github.io/grid-copilot/) built | `docs/design/operator-dashboard.md`, ADR 0020, 0023 |

| Attacks caught · false alarms/day · eTaPR F1 | PCA, frozen on 21.03 | Control checks |
|---|---|---|
| HAI 21.03 held-out | 21/25 · 0.36 · 0.743 | development data |
| HAI 22.04 (spent) | 28/58 · 1.98 · 0.499 | development data |
| HAI 23.05 (spent) | 13/52 · 2.22 · 0.221 | 34/52 · 0.63 · 0.693 |

Scorecards: `docs/phase3-scorecard.md`, `docs/layered-scorecard.md`. HAI 20.07 is the last unread release: do not run
`just graph-exam` or read its labels without the owner's go-ahead.
