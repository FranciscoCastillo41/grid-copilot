# Engineering gold standards

| # | Standard | Owner dir |
|---|---|---|
| 00 | [Cross-cutting](00-cross-cutting.md) — workflow, contracts, gates, testing, security, agentic coding | all |
| 01 | [Data pipeline](01-data-pipeline.md) | `ingest/` |
| 02 | [Mini model](02-model.md) | `model/` |
| 03 | [Evals](03-evals.md) | `evals/` |
| 04 | [Serving](04-serving.md) | `serve/` |
| 07 | [Operator dashboard](07-dashboard.md) (built after 04, with 05); look and behaviour in [`DESIGN.md`](../../DESIGN.md) | `dashboard/` |
| 05 | [Agents](05-agents.md) | `copilot/` |
| 06 | [Business case](06-business-case.md) | `business/` |

Each standard has: goal, architecture, standards, budgets, tests, **Non-negotiables**, and a **Definition of Done** checked by `/phase-gate`.
Budgets are starting targets; change one only with an ADR that shows the measurement.
