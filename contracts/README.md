# Contracts

The only way phases talk to each other. See `docs/standards/00-cross-cutting.md` §3.

| Contract | Version | Spec | Producer test | Consumer test |
|---|---|---|---|---|
| `sensor_frame.v1` | 1.0.0 | `sensor_frame/` | `ingest/crates/hai-ingest/tests/contract.rs` | `python/`, `serve/alerts/internal/source` |
| `pca_scorer.v1` | 1.0.0 | `pca_scorer/` | `model/tests/test_export.py` | `serve/alerts/internal/parity`, `python/tests/test_serving_contracts.py` |
| `check_scorer.v1` | 1.0.0 | `check_scorer/` | `model/tests/test_export_checks.py` | `serve/alerts/internal/parity`, `python/tests/test_serving_contracts.py` |
| `alert.v1` | 1.2.0 | `alert/` | `serve/alerts/internal/incident/golden_test.go` | `python/tests/test_serving_contracts.py` |
| `alerts_api.v1` | 1.3.0 | `alerts_api/` | `serve/alerts/internal/api/api_test.go` | `python/tests/test_serving_contracts.py` |
| `explanation.v1` | 1.0.0 | `explanation/` | `copilot/tests/test_agent.py` | `python/tests/test_serving_contracts.py` |

Planned: `model_artifact.v1`, `eval_report.v1`, `proto/score.v1` (deferred by ADR 0011 until a neural champion
is served).

Each contract has golden fixtures in `contracts/fixtures/<name>/` tested by its producer and every consumer.
Changing one requires an ADR, a version bump, and all consumers updated in the same PR.
