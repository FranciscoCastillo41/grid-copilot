---
name: ship
description: Prepare the current work for a pull request: verify, review, write a conventional commit and PR description.
disable-model-invocation: true
---
1. Run `/verify`. Stop if anything fails.
2. Run the `code-reviewer` subagent on the branch diff (for dashboard work also `design-reviewer` and `frontend-reviewer`, and paste the ticked per-PR Definition of Done from `docs/standards/07-dashboard.md`). Fix blockers and should-fix items, then re-run `/verify`.
3. Commit with Conventional Commits: `type(scope): summary` where scope is the component (ingest, model, evals, infer, alerts, copilot, dashboard, business, contracts, claude). Body says why, not what.
4. Draft the PR description: **What and why**, **How verified** (commands and real results), **Benchmarks/evals** (deltas vs baseline, if relevant), **Risks and rollback**, **ADR** links. Keep the diff under ~400 changed lines; if it is bigger, propose a split.
5. Ask before pushing.
