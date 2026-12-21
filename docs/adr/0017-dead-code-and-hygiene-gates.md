# 0017 · Dead-code and repo-hygiene gates in `just check`

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** The repository grows phase by phase, often from parallel agent sessions. Formatters, linters, type
checkers and tests catch wrong code, but nothing caught code, dependencies or scripts that were simply no longer
used. Unused code costs review time, widens the attack surface (a public repo, ADR 0010), and misleads the next
reader, human or agent. A one-off audit on 2026-12-21 found the repo mostly clean: one unused Rust dependency
(`tracing` in `hai-cli`), one evals config no recipe could run (`hai-21.03-layered-v2.yaml`), six justfile
recipes with no description, and stale docs (the README still called the repo a starter template; STATUS still
listed the 23.05 exam as pending; the bench skill and CLAUDE.md pointed at a `bench/baselines/` folder that never
existed). The goal is to keep it that way automatically.

**Decision:** a new `just check-hygiene` recipe, part of `just check`, so it runs on every PR in GitHub-hosted CI
and on the Mac (item 4 runs in `just check-alerts` and CI's golangci-lint step, where Go linting already lives):
1. **Python dead code: vulture 2.16** over every package at once (contracts, model, evals, copilot when it
   exists, `ingest/bench`, `scripts`), at confidence 60 so unused functions, classes and attributes count, not
   only unused imports. One run across packages, because `evals` uses `model`. Pydantic `model_config`, Typer
   `@app.command` and pytest fixtures are ignored by rule; other false positives live in
   `scripts/vulture_allowlist.py`, each with the reason. Real dead code is deleted, never allowlisted.
2. **Unused or missing Python dependencies: deptry 0.25.1**, per package, with its import name as first party.
3. **Unused Rust crates: cargo-machete 0.9.1** (`--with-metadata`) on each Cargo workspace. Private dead Rust
   code is already an error: rustc's `dead_code` warning under clippy `-D warnings`.
4. **Go: golangci-lint `unused`** (on by default) plus **`unparam`** added to `serve/alerts/.golangci.yml`.
5. **Orphans: `scripts/check_orphans.py`** (standard library only) fails when a file in `scripts/` or
   `ingest/bench/` is named by no other tracked file, when a public recipe has no comment and no other recipe
   runs it, or when the justfile names a script or config that no longer exists (relative to the root or to a
   directory its recipe cds into; comment lines are not checked).

The Python tools run through `uvx` / `uv run --with` at pinned versions, so they enter no `pyproject.toml` or
`uv.lock` (no new project dependency, and no lockfile churn for parallel branches); `uv run --locked` fails
instead of re-locking when a lockfile is stale. cargo-machete is installed in
CI by the existing SHA-pinned `taiki-e/install-action`; locally `cargo install cargo-machete@0.9.1 --locked`.

**Alternatives considered:**
- *`deadcode` (golang.org/x/tools) for exported Go functions:* it cannot type-check the go1.27 standard library
  yet, the same failure that forced govulncheck into binary mode (ADR 0011). Revisit when x/tools catches up.
- *cargo-udeps:* needs a nightly toolchain and a full build; cargo-machete is a fast text scan and good enough
  for a three-crate workspace. 0.10.1 does not compile on Rust 1.97 (`path_is_empty`), hence the 0.9.1 pin.
- *vulture at 80+ confidence (imports and unreachable code only):* too weak; unused functions are the main risk.
- *Coverage-based dead-code detection:* slow, and HAI-data paths are not exercised in CI.

**Consequences:** the ADR 0015 config `hai-21.03-layered-v2.yaml` is named only in a justfile comment, so a
rename would not be caught; acceptable for a frozen one-off config. Also, a new report field on a Pydantic model that only goes to JSON trips vulture until it is added
to the allowlist with a reason; that friction is intended. Every new public recipe needs a comment line. The gate
adds about 2 s locally once the tools are cached. Python tool versions are pinned in the justfile; bumping them
is a one-line PR.

**Verification:** `just check-hygiene` passes on this branch; a scratch test with an unnamed script, an
undocumented recipe and a missing config path made `check_orphans.py` report all three, and parameterised recipes (quoted defaults) are parsed. `golangci-lint run` (v2.16 built
with go1.27.5, `unparam` included) reports 0 issues in `serve/alerts`. The open branch for the
physics-informed graph detector (ADR 0016) also passes vulture and deptry unchanged.
