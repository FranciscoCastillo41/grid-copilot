#!/usr/bin/env bash
# PreToolUse(Bash): block commands that are destructive or bypass the project's gates.
# Exit 2 = block; stderr is shown to Claude so it can correct course.
set -euo pipefail
command -v jq >/dev/null || exit 0
cmd=$(jq -r '.tool_input.command // empty')

block() { echo "Blocked by guard-bash: $1. $2" >&2; exit 2; }

[[ "$cmd" =~ rm[[:space:]]+-[a-zA-Z]*r[a-zA-Z]*f?[[:space:]]+(/|~|\$HOME|\.|\*)([[:space:]]|$) ]] \
  && block "recursive delete of a root, home or project dir" "Delete specific paths instead."
[[ "$cmd" =~ --no-verify ]] && block "--no-verify skips hooks" "Fix the failing check instead."
[[ "$cmd" =~ git[[:space:]]+push.*(main|master) ]] && block "direct push to main" "Push a branch and open a PR."
[[ "$cmd" =~ data/raw ]] && [[ "$cmd" =~ (rm|mv|>|sed[[:space:]]+-i|truncate) ]] \
  && block "data/raw is immutable" "Write derived data under data/processed/."
[[ "$cmd" =~ (^|[[:space:];&|])(pip|pip3)[[:space:]]+install ]] && block "pip install" "Use 'uv add' (ask first) so uv.lock stays the source of truth."
[[ "$cmd" =~ (cat|less|head|tail|grep|rg)[[:space:]].*\.env([[:space:]]|$) ]] && block "reading .env" "Secrets are never read by the agent."
# ADR 0020: dashboard packages come only from docs/standards/07-dashboard-deps.json (added there with an ADR
# first). The parsing (segments, flags, aliases, scopes) lives in the tested checker.
if [[ "$cmd" =~ (pnpm|npm|yarn|bun) ]]; then
  why=$(cd "${CLAUDE_PROJECT_DIR:-.}" && python3 -I scripts/check_frontend.py --install-command "$cmd") \
    || block "${why//$'\n'/; }" "Ask Francisco, then add the package to docs/standards/07-dashboard-deps.json with an ADR before installing."
fi
exit 0
