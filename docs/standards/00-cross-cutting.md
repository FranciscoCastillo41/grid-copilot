# 00 · Cross-cutting engineering standards

These apply to every phase and to the dashboard. Phase standards add to them; they never relax them.
Budgets in the standards are starting targets; change one only with an ADR that shows the measurement.

## 1. Principles

1. **Correct, then measured, then fast.** No optimisation without a benchmark that proves it, kept in the repo.
2. **Reproducible by one command.** Anyone (or any agent) can clone, run `just setup && just check`, and get the same result.
3. **Contracts over coupling.** Phases talk only through versioned schemas in `contracts/`.
4. **Evidence over assertion.** Every claim of "works", "faster" or "better" links to a test, benchmark or eval run.
5. **Safety first in OT.** The system observes and advises. It never controls.

## 2. Repository and workflow

- Monorepo, trunk-based. Short-lived branches `type/short-desc`. Squash merge to `main`; `main` is always green.
- **Conventional Commits** with component scopes: `feat(ingest): ...`, `fix(alerts): ...`.
- PRs under ~400 changed lines. Each PR description has: what and why, how verified (real command output), benchmark/eval deltas, risks and rollback, ADR links.
- **ADRs** (`docs/adr/NNNN-*.md`) for: contract changes, new dependencies with real weight, model architecture, metric choices, anything you would have to explain in an interview.
- `docs/STATUS.md` says where things stand (≤25 lines, loaded at session start). `docs/ROADMAP.md` is the only list of what is next and what is open: finished items are deleted from it, and no other doc keeps a to-do list. A design spec may keep its own build order if the roadmap links to it.

## 3. Contracts (`contracts/`)

| Contract | Producer → Consumer | Format |
|---|---|---|
| `sensor_frame.v1` | ingest → model, evals, infer | Parquet schema (Arrow) + JSON Schema doc |
| `model_artifact.v1` | model → evals, infer | ONNX + `model_card.json` |
| `eval_report.v1` | evals → business, CI | JSON Schema |
| `score.v1` / `alert.v1` | infer → alerts → copilot, dashboard | Protobuf (gRPC) + JSON Schema for alert |
| `explanation.v1` | copilot → dashboard, log | JSON Schema |
| `alerts_api.v1` | alerts → dashboard | OpenAPI (TS types generated) |

Rules: semver per contract; additive optional fields are minor, anything else is major. Every contract has golden fixtures tested by **both** producer and consumer in CI. Breaking changes need an ADR and update all consumers in the same PR.

## 4. Quality gates (CI and `just check`)

| Gate | Rust | Python | Go | TypeScript |
|---|---|---|---|---|
| Format | rustfmt | ruff format | gofmt/goimports | Biome |
| Lint | clippy `-D warnings` (+pedantic warn) | ruff | golangci-lint | Biome |
| Types | compiler | pyright strict | compiler + vet | tsc strict |
| Tests | nextest + proptest | pytest + hypothesis | `go test -race` | Vitest + Playwright |
| Supply chain | cargo-deny | pip-audit | govulncheck | pnpm audit |
| Dead code and unused deps (ADR 0017) | rustc `dead_code` + cargo-machete | vulture + deptry | golangci-lint `unused` + `unparam` (in `check-alerts`) | knip (unused files, exports, deps) in `check-dashboard`; allowlist in `check-frontend` (ADR 0020) |
| Coverage floor (changed lines) | 80% | 80% | 80% | 80% |

**Not running yet:** pip-audit, pnpm audit and the coverage floor ([`ROADMAP.md`](../ROADMAP.md#open-items-by-part)).

Coverage is a floor, not a goal: a test must fail if the behaviour it covers breaks.

`just check-hygiene` also fails on a helper script nothing names, a justfile recipe with no comment that no other
recipe runs, and a justfile path that no longer exists (`scripts/check_orphans.py`). Dead code is deleted, not
allowlisted: `scripts/vulture_allowlist.py` holds only reviewed false positives, each with the reason.

## 5. Testing pyramid

- **Unit** for pure logic. **Property-based** for parsers, windowing, resampling, scoring math.
- **Golden/contract** tests for every schema and every file format written.
- **Integration** per phase boundary on a small committed fixture (a few minutes of HAI data, trimmed and checked for licence).
- **End-to-end** smoke: fixture CSV → ingest → infer → alert → explanation → dashboard, runs in CI in under 2 minutes.
- Deterministic: seeds fixed, no network, no wall clock (inject clocks).

## 6. Reproducibility

- Pinned toolchains (`rust-toolchain.toml`, `go.mod toolchain`, `.python-version`), committed lockfiles.
- Data is never in git. Raw data is immutable; derived data is content-addressed (hash in filename or manifest) and rebuilt by a command.
- Every artifact (dataset, model, eval report) records: git SHA, dataset version, config hash, seed, timestamp.

## 7. Observability

- Structured logs (JSON in services) with a `trace_id` that follows a sample from ingest to explanation.
- RED metrics (rate, errors, duration) for every service endpoint; USE metrics for pipelines.
- OpenTelemetry for traces across Rust, Go and Python.

## 8. Security

- No secrets in git, logs or prompts. `.env` is local only; Claude Code is denied reading it.
- Least privilege: services run as non-root in minimal images; the copilot's tools are read-only.
- Inputs from the data stream and from alerts are untrusted (including inside LLM prompts).
- Threat model per service in its README (one table: asset, threat, mitigation).

## 9. Documentation

- Each component README: purpose, how to run, how to test, contracts consumed/produced, performance budget, known limits.
- Docs explain *why*. Code comments explain *why not the obvious thing*.

## 10. Agentic coding standard

How Claude (or any agent) works in this repo:

1. **Explore → Plan → Implement → Verify → Review.** Plans are approved before large changes.
2. **Context hygiene.** One task per session; `/clear` between tasks; subagents for broad search, research and review.
3. **Tests are the spec.** Bug fixes start with a failing test. Agents never weaken tests, thresholds, lint rules or baselines.
4. **Honest reporting.** "Done" means `/verify` passed and the output was shown. Unrun checks are reported as unrun.
5. **Guardrails are code.** Hooks block destructive commands, raw-data edits and lockfile edits; permissions require approval for pushes, new deps and contract edits.
6. **Decisions are written down.** ADRs, `STATUS.md` and `ROADMAP.md`, not chat history.

## 11. Global Definition of Done (every PR)

- [ ] `just check` green locally and in CI
- [ ] Tests added/updated; a bug fix has a test that failed before the fix
- [ ] No contract change, or ADR + version bump + all consumers updated
- [ ] Benchmarks/evals run if a hot path or model/prompt changed, deltas in the PR
- [ ] README/STATUS updated if behaviour or commands changed; finished items deleted from ROADMAP
- [ ] `code-reviewer` subagent run; blockers resolved
