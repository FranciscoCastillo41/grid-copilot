# Grid Monitoring Copilot

Detects equipment faults and cyberattacks in power-plant sensor data (the HAI industrial control dataset), raises
live alerts, and will explain each alert to an operator in plain English. Built in phases: a Rust ingest pipeline
(`ingest/`), anomaly detectors (`model/`), honest evaluation (`evals/`), a Go alert service (`serve/alerts`) and an
operator dashboard (`dashboard/`).
Where each phase stands: [`docs/STATUS.md`](docs/STATUS.md). Decisions: [`docs/adr/`](docs/adr/).

## What's here

```
CLAUDE.md                      Project memory: map, commands, workflow, non-negotiables (loaded every session)
.claude/settings.json          Permissions (allow / ask / deny) and hooks, shared with the repo
.claude/hooks/                 guard-bash (blocks destructive cmds), protect-paths (raw data, lockfiles,
                               generated code, secrets), format-on-edit, session-context (branch + STATUS)
.claude/rules/                 Path-scoped rules: rust, python, go, typescript, and one per phase
.claude/agents/                code-reviewer, test-engineer, standards-auditor, researcher
.claude/skills/                /verify, /phase-gate <n>, /adr <title>, /bench <component>, /ship
docs/standards/                00 cross-cutting + 01–07 gold standards with Definitions of Done
docs/adr/  docs/STATUS.md      Decisions and current state
contracts/                     Schemas between phases (source of truth)
justfile  .github/workflows/   One command gate (`just check`) used by you, Claude and CI
```

## Prerequisites

`just`, `jq` (hooks), Rust (rustup), `uv`, Go, Node + pnpm, Docker. Optional: `cargo-nextest`, `cargo-deny`, `cargo-machete`, `golangci-lint`, `govulncheck`, `buf`.

## Personal overrides

Put personal preferences in `CLAUDE.local.md` and `.claude/settings.local.json` (both gitignored). Your global `~/.claude/` still applies underneath.

## Daily loop with Claude

1. Start a session; the hook shows branch and STATUS.
2. Ask for a plan for the task; approve it.
3. Let Claude implement in small steps with `just check-<component>`.
4. `/verify`, then `/ship`. At the end of a phase, `/phase-gate <n>`.

## License and data credit

The code and documentation in this repository are licensed under the [Apache License 2.0](LICENSE).

This project uses the **HAI (HIL-based Augmented ICS) security dataset** by the Affiliated Institute of ETRI,
<https://github.com/icsdataset/hai>, licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
The dataset itself is not in this repository: `just fetch-hai` downloads it into the gitignored `data/raw/`.

Two small samples of HAI 21.03 are committed as test fixtures, plus a recording made from its test files and a tag dictionary taken from its documentation.
They are not covered by the Apache license; they stay under CC BY-SA 4.0, and so does anything derived from them:

| Path | What it is | Changes from the original |
|---|---|---|
| `ingest/tests/fixtures/hai-21.03/` | 600-second slices of `train1` and `test1` | trimmed rows only |
| `contracts/fixtures/sensor_frame/` | `sensor_frame.v1` Parquet built from those slices | converted by `ingest/` |
| `serve/alerts/configs/tags-hai.json` | Tag descriptions, units and ranges from the HAI technical details (table "HAI data points", upstream commit `2a814ce`) | units normalised (℃ to °C, ㎛ to µm); old 21.03 tag names mapped to the documented ones (`same_as`) |
| `dashboard/replay/recording.json` | Alarms, readings and attack times from the five test files, for the public replay (ADR 0023) | scored by this project's detector |

Each fixture folder has a `NOTICE.md` with the exact rows taken and the upstream commit; the tag dictionary names
its source inside the file.
