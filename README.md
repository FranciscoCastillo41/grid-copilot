# Grid Monitoring Copilot

Detects equipment faults and cyberattacks in power-plant sensor data (the HAI industrial control dataset), raises
live alerts, and explains each alert to an operator in plain English. It is advisory only: nothing here can control a plant.

[![An operator works a recorded attack from the first alarm to the shift handover, mostly from the keyboard](docs/images/demo.webp)](https://franciscocastillo41.github.io/grid-copilot/)

**Try it: [the operator's console replaying 12 recorded attacks](https://franciscocastillo41.github.io/grid-copilot/)**. The alarms and
readings are real, but the detector was built with these attacks in view: on attacks it had not seen
it caught [34 of 52](evals/results/hai-checks.md). The copilot's explanations there are examples until its model has been run
on this data. The clip above still shows the earlier detector's alarms.

| Every instrument on the plant, against normal | A handover that writes itself |
|---|---|
| ![The boiler drawn with each sensor's reading](dashboard/tests/ui/snapshots/diagram-light.png) | ![The shift handover page](dashboard/tests/ui/snapshots/handover-dark.png) |

**On real machines:** tested once on 31 real wind turbines, it alarmed before 27 of 33 faults, but also on 27 of 40 healthy
stretches. That is not enough to claim it finds real faults ([design, result and why](docs/adr/0026-real-wind-turbine-test.md)).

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

`just`, `jq` (hooks), Rust (rustup), `uv`, Go, Node + pnpm, Docker. Optional: `cargo-nextest`, `cargo-deny`, `cargo-machete`, `golangci-lint`, `govulncheck`, `buf`.

Then `just setup` and `just check`, the one gate used locally and in CI.

## License and data credit

The code and documentation in this repository are licensed under the [Apache License 2.0](LICENSE).

This project uses the **HAI (HIL-based Augmented ICS) security dataset** by the Affiliated Institute of ETRI,
<https://github.com/icsdataset/hai>, licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
The dataset itself is not in this repository: `just fetch-hai` downloads it into the gitignored `data/raw/`.

The test on real wind turbines ([ADR 0026](docs/adr/0026-real-wind-turbine-test.md)) uses **CARE to Compare** v6 by Christian Gück
and Cyriana Roelofs, <https://zenodo.org/records/15846963>, also CC BY-SA 4.0. `just fetch-care` downloads it;
only our scores of it are committed (`evals/results/care-v6.*`).

Two small samples of HAI 21.03 are committed as test fixtures, plus a recording made from its test files and a tag dictionary taken from its documentation.
They are not covered by the Apache license; they stay under CC BY-SA 4.0, and so does anything derived from them:

| Path | What it is | Changes from the original |
|---|---|---|
| `ingest/tests/fixtures/hai-21.03/` | 600-second slices of `train1` and `test1` | trimmed rows only |
| `contracts/fixtures/sensor_frame/` | `sensor_frame.v1` Parquet built from those slices | converted by `ingest/` |
| `serve/alerts/configs/tags-hai.json` | Tag descriptions, units and ranges from the HAI technical details (table "HAI data points", upstream commit `2a814ce`) | units normalised (℃ to °C, ㎛ to µm); old 21.03 tag names mapped to the documented ones (`same_as`); `P2_CO_rpm` and `P2_HILout`, which the table lacks, described by their inferred role |
| `dashboard/replay/recording.json` | Alarms, readings and attack times from the five test files, for the public replay (ADR 0023) | scored by this project's detector |
| `docs/images/demo.webp` | One of those attacks played in the console, with the earlier PCA detector | captions added, the wait for the alarm to clear sped up |

Each fixture folder has a `NOTICE.md` with the exact rows taken and the upstream commit; the tag dictionary names
its source inside the file.
