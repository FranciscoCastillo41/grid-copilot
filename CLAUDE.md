# Grid Monitoring Copilot

Detects equipment faults and cyberattacks in power-plant sensor data (HAI ICS dataset),
sends live alerts, and explains each alert to an operator in plain English.

Built in six phases plus an operator dashboard. Each phase consumes the previous phase's output through a versioned contract.

| Phase | Dir | Lang | Standard |
|---|---|---|---|
| 1 Data pipeline | `ingest/` | Rust | `docs/standards/01-data-pipeline.md` |
| 2 Mini model | `model/` | Python | `docs/standards/02-model.md` |
| 3 Evals | `evals/` | Python | `docs/standards/03-evals.md` |
| 4 Serving | `serve/infer` (Rust), `serve/alerts` (Go) | Rust, Go | `docs/standards/04-serving.md` |
| 5 Agents | `copilot/` | Python | `docs/standards/05-agents.md` |
| 6 Business case | `business/` | Markdown + Python | `docs/standards/06-business-case.md` |
| Dashboard (after 4, with 5) | `dashboard/` | TypeScript/React | `docs/standards/07-dashboard.md` + `DESIGN.md` |

The Python packages are one uv workspace (ADR 0022): one `uv.lock` and one `.venv` at the root; add a dependency to the
package that imports it.

Shared: `contracts/` (schemas between phases, source of truth), `docs/STATUS.md` (where things stand),
`docs/ROADMAP.md` (the only list of what is next and open), `docs/adr/` (decisions),
`docs/standards/00-cross-cutting.md` (rules for every phase).

## Commands

- `just check` : fmt check + lint + typecheck + tests for every component that exists. This is the gate.
- `just check-<ingest|model|evals|infer|alerts|copilot|business|frontend|dashboard>` : same, one component. Use this while iterating. `check-frontend` is the design-token and dashboard guardrail check (ADR 0020).
- `just check-hygiene` : dead code, unused dependencies, orphaned scripts and recipes (ADR 0017). Part of `just check`.
- `just business` : regenerate the business case from the eval reports (ADR 0021). Run it after changing an eval report it cites.
- `just fmt` : format everything.
- `just bench` / `just eval` : benchmarks (compare with `ingest/BENCHMARKS.md`, `serve/BENCHMARKS.md`) and the eval smoke suite.

## How to work

1. **Explore before editing.** Read the code you will touch and the phase standard. For broad searches, use a subagent so the main context stays clean.
2. **Plan anything non-trivial.** More than ~50 lines, a new dependency, or a contract change: write the plan (files, approach, tests, risks) and get approval first.
3. **Test first** for bug fixes (failing test reproduces the bug) and for contract changes.
4. **Small steps.** Run `just check-<component>` after each meaningful edit, not only at the end.
5. **Verify before "done".** Run `/verify`. Quote the real output. Never claim a check passed that you did not run and see pass.
6. **Review.** For non-trivial diffs, run the `code-reviewer` subagent and address its findings before handing back.
7. **One task per session.** Use `/clear` between unrelated tasks. Record decisions in an ADR (`/adr`), not in chat.

## Non-negotiables

- Never modify `data/raw/`. Never commit data, model weights, or secrets (`.env` is never read).
- Contracts in `contracts/` change only with an ADR, a version bump, and every consumer updated in the same PR.
- Time series are split by time, never randomly. No information from the future may reach a feature.
- Never weaken a test, lint rule, eval threshold, or baseline to get green. Stop and ask.
- Ask before adding a dependency, and say why the standard library or an existing dependency is not enough.
- The copilot is **advisory only**. No code path may write to, or send commands to, a control system.
- Every number in `business/` or a README traces to an eval run id or a cited source.
- Prefer boring, explicit code over clever code. Delete dead code; do not comment it out.
- Dashboard UI uses only `design/tokens.json` values and `DESIGN.md` components; colour only for abnormal states, never alone (ADR 0020). Use the `ui-change` skill.

## Domain gotchas

- HAI is sampled at 1 Hz. Check for gaps and duplicate timestamps before windowing.
- HAI training files are (mostly) normal operation; attacks are labelled in the test files. Record the dataset version (e.g. 23.05) in every artifact.
- Point-adjusted F1 inflates anomaly scores. Use eTaPR / time-aware precision-recall (see evals standard).
- Operators lose trust fast: a false alarm costs more than a few seconds of detection latency. Track both.

Language and phase rules load automatically from `.claude/rules/` when you touch matching files.
Personal overrides go in `CLAUDE.local.md` or `.claude/settings.local.json` (both gitignored).
