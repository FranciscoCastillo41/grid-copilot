# Roadmap

The one list of what is next. Where things stand is [`STATUS.md`](STATUS.md); why things are the way they are is
[`adr/`](adr/). When an item ships, delete it here and update STATUS; do not keep a "done" list, git has it. Component
READMEs describe what exists and link here for what does not.

**Parked on 2026-12-23.** Nothing below is scheduled. A review of the whole codebase ended the same day; its fixes are
merged and what it left open is in [Before showing it widely](#before-showing-it-widely) and the table at the end.

## Before showing it widely

- **README:** the two pictures under "Try it" are test snapshots with made-up readings; use the replay's or say so. State the
  HAI result in a table and say that HAI is a testbed with staged attacks. Say that the wind figures come from the rule
  as retimed. Add a quickstart. Under Prerequisites, the tools `just check` needs are listed as optional, `buf` is not needed, and
  Playwright's browser and the Linux-only snapshots are not mentioned.
- **Credits:** Hill of Towie (CC BY 4.0, zenodo 20204946) is missing from the README. `contracts/fixtures/pca_scorer/` and
  `check_scorer/` come from HAI and have no `NOTICE.md` or table row; nor do the replay's snapshots.
- **Demo:** record `docs/images/demo.webp` and its video again with the control checks.
- **Measurements:** one last round on the finished code, with serving on the Mac.
- **Copilot results:** run the 60 incidents again before quoting them. The published runs predate the present prompts, checker
  and gate.

## In order

1. **Real explanations in the [public replay](https://franciscocastillo41.github.io/grid-copilot/)** (ADR 0023): replace its examples with the
   real model's ([run 2](../evals/results/copilot/README.md)) once it passes its gate.
2. **Twenty trends at once inside the chart budget** (07-dashboard.md): the last open part of the
   [dashboard spec](design/operator-dashboard.md#8-build-order). No screen draws more than four yet.
3. **3 AM drills**: [hidden faults in the running system](#3-am-drills).

Copilot red team (ADR 0023) follow-ups: build the escalation and checks from structured fields instead of word lists
(blind round 2 still gets 51 of 155 attacks past the checker), add a second-model safety review once a key exists,
then write and publish blind round 3.

**Copilot on real models:** it [fails its gate](../evals/results/copilot/README.md) with 40% fallbacks. Next, on new
alarms rather than the 60: stop the checker from rejecting harmless wording ("three tags", "PCV01", "µm"), catch a setpoint
that moves without demand, and get p90 under 15 s. Then calibrate the judge on 20 hand-graded explanations.
After that, feedback from field engineers.

## 3 AM drills

**Question:** when the system breaks at a bad moment, can it be diagnosed and fixed from its own alerts and logs?

- Leave the full stack running on replayed data. A script picks a fault and a random time, and seals both in a file that
  stays unopened until the drill ends.
- Faults to cover: service killed, disk full, stream stalled, clock wrong, dropped or renamed tag, stuck webhook, model
  endpoint down, wrong scorer file.
- Each drill ends with a write-up: what was seen, time to notice, time to fix, cause, and what changed so it is caught sooner.
  Each write-up says it was a drill.
- The faults hit our own processes and data only. Nothing here touches a control system.

Needs first: an alert when a plant's data stops, and somewhere for the system to run for weeks. Done when three drills are
written up and each fix has a test.

## Open items by part

Not scheduled. Each closes a gap in the part's Definition of Done (`docs/standards/`) or a known limit.

| Part | Open |
|---|---|
| Ingest | `hai-replay`: stream a split at 1×–1000× with backpressure. Out-of-range checks from train-only tag ranges (needs a contract and ADR). Opt-in forward-fill with a limit, recorded in the manifest. 1M rows/s per core (now ~450k in the parse stage; one-thread gzip is the floor; a faster backend such as `zlib-rs` is a dependency decision). Record the 23.05 label file in the manifest (contract minor bump) |
| Model | ONNX export, parity test and model card (`model_artifact.v1`; dependency approval). MLflow, or an ADR for `run.json` only. Python/Rust windowing test (needs `serve/infer`). CI smoke-train on the committed fixture (today: synthetic data) |
| Evals | `eval_report.v1` contract. Four data ablations. CI regression gate. eTaPR check against the original reference code. The CARE and Hill of Towie exam locks are per plan name, not per release. When HAI 20.07 is read, add it to `RELEASES_READ` in the same commit as its lock. Plots |
| Real machines | Comparing each turbine with its siblings works on faults we added (ADR 0027), but nothing yet shows a warning before a real failure. Open: a fleet with a labelled component-failure log. CARE farms B and C and the Hill of Towie turbines are spent up to June 2022 |
| Serving | Site calibration procedure (ADR 0012 showed that moving the alarm line alone is not enough). Grafana JSON. HTTP load test, memory under 1,000 incidents, and benchmarks on the Mac. OpenTelemetry export (new dependency). Signed webhooks. One missing second closes an incident and pages again when it reopens (needs an ADR: it changes what counts as one alarm). `serve/infer` only if a neural model wins |
| Copilot | In `watch`, a 4xx that hits every alarm, such as a revoked token, passes them unexplained; it should stop. Tool calls are not cut off at the deadline. A golden set whose causes cannot be told apart by shape alone (a four-line rule gets 60 of 60). OpenTelemetry export. Cost and latency dashboards per incident. MCP server over the read-only tools. Grouped explanations in bursts. Record whether operators accepted an explanation |
| Dashboard | A production proxy that adds the API token and terminates TLS |
| Layered detector | `just layered-post-exam` on 23.05 has not been run; low value now that the vote lost to PCA on the clean 22.04 exam |
| Control checks (ADR 0029) | Blind to attacks on cooling, heating or the turbine alone (0 of 15 on 23.05). The README demo and its video still show PCA's alarms. Not tested on real equipment faults; no public power plant data with labelled ones is known. HAI 20.07 is unread and could confirm the result. No further detector is planned here |
| Physics checks | They alarmed almost continuously on 22.04; they need per-site checks before they can vote (`docs/layered-scorecard.md`) |
| Fleet | Nothing built beyond one site; order in the [fleet design](design/fleet-architecture.md#11-build-order), starting with `site_bundle.v1` |
| Tooling | In the `justfile`, `setup`, `fmt`, `bench` and `eval` hide a failed command (`\|\| true`, `\|\| echo`), so CI's `just eval` step cannot fail. Pin `govulncheck`, `cargo-nextest`, `cargo-deny`, `golangci-lint` and Node in CI, and point the Go cache at `serve/alerts/go.sum`. `.env.example` lists variables nothing reads and lacks `ALERTS_TOKEN_SHA256` |
| Standards and ADRs | The standards name gates that do not exist (pip-audit, pnpm audit, a coverage floor, nightly fuzzing) and rules not followed (PR size); build them or drop them. `/verify` compares with `evals/baselines/`, which does not exist. Two ADRs are numbered 0023. Squash merges hide the commits that show plans were fixed before their exams; link them. Write down the rule for accepting a detector |
