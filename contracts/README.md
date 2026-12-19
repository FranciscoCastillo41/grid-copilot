# Contracts

The only way phases talk to each other. See `docs/standards/00-cross-cutting.md` §3.

| Contract | Version | Spec | Producer test | Consumer test |
|---|---|---|---|---|
| `sensor_frame.v1` | 1.0.0 | `sensor_frame/` | `ingest/crates/hai-ingest/tests/contract.rs` | `python/` |

Planned: `model_artifact.v1`, `eval_report.v1`,
`proto/score.v1`, `alert.v1`, `explanation.v1`, `alerts_api.v1` (OpenAPI).

Each contract has golden fixtures in `contracts/fixtures/<name>/` tested by its producer and every consumer.
Changing one requires an ADR, a version bump, and all consumers updated in the same PR.
