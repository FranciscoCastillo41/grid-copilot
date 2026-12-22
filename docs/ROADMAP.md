# Roadmap

The one list of what is next. Where things stand is [`STATUS.md`](STATUS.md); why things are the way they are is
[`adr/`](adr/). When an item ships, delete it here and update STATUS; do not keep a "done" list, git has it. Component
READMEs describe what exists and link here for what does not.

## In order

1. **Publish the public replay** (built, ADR 0023): switch on GitHub Pages, link it from the README, then replace its
   example explanations with a real model's once that run exists.
2. **Rest of the dashboard** (steps 4–5 in the [dashboard spec](design/operator-dashboard.md#8-build-order)): tag view and plant diagram on the
   sensor history (ADR 0024), times in the plant's own zone, shift handover, README screenshots and a 60-second recording.
3. **Test on real machines**: [wind turbine data](#real-machine-test).
4. **3 AM drills**: [hidden faults in the running system](#3-am-drills).

Alongside: an LSTM autoencoder challenger to PCA (pre-registered in its own ADR before any result).

Copilot red team (ADR 0023) follow-ups: build the escalation and checks from structured fields instead of word lists
(blind round 2 still gets 51 of 155 attacks past the checker), add a second-model safety review once a key exists,
then write and publish blind round 3.

**Waiting on a model API key:** the first real copilot run (`just eval-copilot`) and the red team on a real model
(`just eval-copilot-redteam --config ...`), then 20 hand-graded explanations to
calibrate the judge, then measured cost and explanation quality in `business/`. After that, feedback from field engineers.

## Real-machine test

**Question:** does the detector find real faults on real equipment, not only staged attacks on a testbed? Publish the
result, good or bad.

| Dataset | What it has | Licence | Fit |
|---|---|---|---|
| [CARE to Compare](https://zenodo.org/records/14006163/latest) (proposed for scoring) | 36 turbines at 3 wind farms, 95 datasets, 45 of them with a labelled event that led to a fault; a year of training data each; [10-minute averages](https://www.arxiv.org/pdf/2404.10320) | CC BY-SA 4.0 | Labelled, so catches and false alarms can be counted |
| [Kelmarsh](https://zenodo.org/records/16807551) | 6 Senvion MM92 turbines, 2016–2024, 10-minute data plus event logs | CC BY 4.0 | One known site over many years, but its page mentions no fault labels, so we would have to derive them from the logs |
| [Petrobras 3W 2.0.0](https://arxiv.org/html/2507.01048v1) | Offshore oil wells: 1,119 real, 1,089 simulated and 20 hand-drawn instances, 9 kinds of labelled event | CC BY 4.0 | Same 1 Hz rate as HAI; the alternative if wind does not fit. Use the real instances only |

Before any result: an ADR that fixes the dataset, split, metrics and alarm rule, as ADR 0009 did. Known obstacle: wind data
arrives every 10 minutes and HAI every second, so the 10 s smoother, the alarm timing and the contract's 1 Hz grid do not
carry over unchanged. Done when a scorecard is committed with false alarms, faults caught and warning time, and the data
credited in the README.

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
| Evals | `eval_report.v1` contract. Four data ablations. CI regression gate. eTaPR check against the original reference code. Plots |
| Serving | Site calibration procedure (ADR 0012 showed that moving the alarm line alone is not enough). Grafana JSON. HTTP load test, memory under 1,000 incidents, and benchmarks on the Mac. OpenTelemetry export (new dependency). Signed webhooks. `serve/infer` only if a neural model wins |
| Copilot | OpenTelemetry export. Cost and latency dashboards per incident. MCP server over the read-only tools. Grouped explanations in bursts. Record whether operators accepted an explanation |
| Dashboard | A production proxy that adds the API token and terminates TLS |
| Layered detector | `just layered-post-exam` on 23.05 has not been run; low value now that the vote lost to PCA on the clean 22.04 exam |
| Physics checks | They alarmed almost continuously on 22.04; they need per-site checks before they can vote (`docs/layered-scorecard.md`) |
| Fleet | Nothing built beyond one site; order in the [fleet design](design/fleet-architecture.md#11-build-order), starting with `site_bundle.v1` |
