---
name: verify
description: Run the full quality gate for the components touched on this branch and report results honestly. Use before saying any task is done.
---
1. Find touched components: `git diff --name-only main...HEAD` plus `git status --porcelain`. Map paths to components: ingest, model, evals, infer (serve/infer), alerts (serve/alerts), copilot, business, dashboard. A changed eval report also touches business (ADR 0021).
2. Run `just check-<component>` for each touched component. If `contracts/` changed, run `just check` (everything).
3. If the change touches a hot path (ingest readers/writers, serve/*), also run `just bench` and compare with the baseline. Flag any regression over 5%.
4. If the change touches `model/`, `evals/` or `copilot/` prompts, run `just eval`. It only passes or fails: there is no committed baseline to compare with yet (`docs/ROADMAP.md`, Evals).
5. Report: one line per command with PASS or FAIL, and for each FAIL the relevant lines of output. Never summarise a failure as a pass. If something could not run, say so and why.
