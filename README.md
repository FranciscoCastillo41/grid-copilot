# Grid Monitoring Copilot — starter

Drop this folder in as the root of a new repo. It contains the project's Claude Code setup and engineering standards; the code for each phase gets added as you go.

## What's here

```
CLAUDE.md                      Project memory: map, commands, workflow, non-negotiables (loaded every session)
.claude/settings.json          Permissions (allow / ask / deny) and hooks, shared with the repo
.claude/hooks/                 guard-bash (blocks destructive cmds), protect-paths (raw data, lockfiles,
                               generated code, secrets), format-on-edit, session-context (branch + STATUS)
.claude/rules/                 Path-scoped rules: rust, python, go, typescript, and one per phase
.claude/agents/                code-reviewer, test-engineer, standards-auditor, researcher
.claude/skills/                /verify, /phase-gate <n>, /adr <title>, /bench <component>, /ship
docs/standards/                00 cross-cutting + 01–07 gold standards with Definitions of Done
docs/adr/  docs/STATUS.md      Decisions and current state
contracts/                     Schemas between phases (source of truth)
justfile  .github/workflows/   One command gate (`just check`) used by you, Claude and CI
```

## Prerequisites

`just`, `jq` (hooks), Rust (rustup), `uv`, Go, Node + pnpm, Docker. Optional: `cargo-nextest`, `cargo-deny`, `golangci-lint`, `govulncheck`, `buf`.

## Personal overrides

Put personal preferences in `CLAUDE.local.md` and `.claude/settings.local.json` (both gitignored). Your global `~/.claude/` still applies underneath.

## Daily loop with Claude

1. Start a session; the hook shows branch and STATUS.
2. Ask for a plan for the task; approve it.
3. Let Claude implement in small steps with `just check-<component>`.
4. `/verify`, then `/ship`. At the end of a phase, `/phase-gate <n>`.
