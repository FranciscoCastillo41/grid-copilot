# Grid Monitoring Copilot

Detects equipment faults and cyberattacks in power-plant sensor data (the HAI industrial control dataset), raises
live alerts, and explains each alert to an operator in plain English. It is advisory only: nothing here can control a plant.

[![An operator works a recorded attack from the first alarm to the shift handover, mostly from the keyboard](docs/images/demo.webp)](https://franciscocastillo41.github.io/grid-copilot/)

**Try it: [the operator's console replaying 12 recorded attacks](https://franciscocastillo41.github.io/grid-copilot/)**. The alarms and
readings are real, but the detector was built with these attacks in view: on attacks it had not seen
it caught [34 of 52](evals/results/hai-checks.md). The copilot's explanations there are examples until its model has been run
on this data. The clip above still shows the earlier detector's alarms.

HAI is a testbed with staged attacks, not a working plant. This is its 23.05 release, whose attacks neither detector was built
with. The totals of earlier detectors on it were known, so it is not a blind test for the project ([ADR 0029](docs/adr/0029-control-checks.md)):

| Detector | Attacks caught | False alarms a day |
|---|---|---|
| Control checks, in use now | 34 of 52 | 0.63 |
| PCA, the one before | 13 of 52 | 2.22 |

The two pictures below are test snapshots with made-up readings.

| Every instrument on the plant, against normal | A handover that writes itself |
|---|---|
| ![The boiler drawn with each sensor's reading](dashboard/tests/ui/snapshots/diagram-light.png) | ![The shift handover page](dashboard/tests/ui/snapshots/handover-dark.png) |

**On real machines:** tested once on 31 real wind turbines, the earlier detector, adjusted for data that comes every 10
minutes, alarmed before 27 of 33 faults, but also on 27 of 40 healthy stretches. That is not enough to claim it finds real
faults ([design, result and why](docs/adr/0026-real-wind-turbine-test.md)).

Where it stands: [`docs/STATUS.md`](docs/STATUS.md). What is next: [`docs/ROADMAP.md`](docs/ROADMAP.md).

## What's here

| Folder | What |
|---|---|
| `ingest/` | Rust pipeline: raw HAI files to checked Parquet |
| `model/` | Anomaly detectors (Python) |
| `evals/` | Scoring, one-shot final exams and their reports |
| `serve/alerts/` | Go service: live scoring, incidents, audit log, API |
| `copilot/` | The agent that explains each alarm |
| `dashboard/` | The operator's console (TypeScript, React) |
| `business/` | Cost and value, generated from the eval reports |
| `contracts/` | Versioned schemas between the parts |
| `docs/` | Status, roadmap, scorecards, designs, engineering standards, decisions (`adr/`) |
| `.claude/`, `CLAUDE.md` | How coding agents work here: rules, hooks, reviewers, skills |

## Prerequisites

To run it: `just`, Rust (rustup), `uv`, Go, Node and pnpm. Then `just setup`, and `just alerts & just dashboard` opens the
console on ten minutes of HAI and a made-up plant at http://localhost:5173.

`just check` is the one gate used locally and in CI. It also needs `cargo-nextest`, `cargo-deny`, `cargo-machete`,
`golangci-lint`, `govulncheck` and Playwright's browser (`pnpm exec playwright install chromium` in `dashboard/`). The
screenshots it compares were drawn on Linux, so on a Mac that part runs in Playwright's container and needs Docker. The
Claude Code hooks need `jq`.

## License and data credit

The code and documentation in this repository are licensed under the [Apache License 2.0](LICENSE).

This project uses the **HAI (HIL-based Augmented ICS) security dataset** by the Affiliated Institute of ETRI,
<https://github.com/icsdataset/hai>, licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
The dataset itself is not in this repository: `just fetch-hai` downloads it into the gitignored `data/raw/`.

The test on real wind turbines ([ADR 0026](docs/adr/0026-real-wind-turbine-test.md)) uses **CARE to Compare** v6 by Christian Gück
and Cyriana Roelofs, <https://zenodo.org/records/15846963>, also CC BY-SA 4.0. `just fetch-care` downloads it;
only our scores of it are committed (`evals/results/care-v6.*`).

The second turbine test ([ADR 0027](docs/adr/0027-relearning-normal-on-ten-years-of-turbines.md)) uses **Hill of Towie** v2,
<https://zenodo.org/records/20204946>, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). `just fetch-hot`
downloads it; only our scores of it are committed (`evals/results/hot-v2.*`).

Two small samples of HAI 21.03 are committed as test fixtures, plus a recording made from its test files and a tag dictionary taken from its documentation.
They are not covered by the Apache license; they stay under CC BY-SA 4.0, and so does anything derived from them:

| Path | What it is | Changes from the original |
|---|---|---|
| `ingest/tests/fixtures/hai-21.03/` | 600-second slices of `train1` and `test1` | trimmed rows only |
| `contracts/fixtures/sensor_frame/` | `sensor_frame.v1` Parquet built from those slices | converted by `ingest/` |
| `contracts/fixtures/pca_scorer/`, `contracts/fixtures/check_scorer/` | Detectors fitted on the `train1` slice, and their scores on the `test1` slice | computed by `model/` |
| `serve/alerts/configs/tags-hai.json` | Tag descriptions, units and ranges from the HAI technical details (table "HAI data points", upstream commit `2a814ce`) | units normalised (℃ to °C, ㎛ to µm); old 21.03 tag names mapped to the documented ones (`same_as`); `P2_CO_rpm` and `P2_HILout`, which the table lacks, described by their inferred role |
| `dashboard/replay/recording.json` | Alarms, readings and attack times from the five test files, for the public replay (ADR 0023) | scored by this project's detector |
| `dashboard/tests/replay/snapshots/` | Screenshots of that recording in the console | drawn by the dashboard's tests |
| `docs/images/demo.webp` | One of those attacks played in the console, with the earlier PCA detector | captions added, the wait for the alarm to clear sped up |

The slices, the Parquet and the recording each have a `NOTICE.md` with the rows taken and their source; the tag dictionary names
its source inside the file.
