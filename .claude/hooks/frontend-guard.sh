#!/usr/bin/env bash
# Run by format-on-edit.sh after formatting: the frontend guardrails (ADR 0020) on a dashboard file, DESIGN.md or
# the design tokens right after an agent writes it. Exit 2 shows the problems to Claude, which fixes them first.
command -v jq >/dev/null || exit 0
f=$(jq -r '.tool_input.file_path // empty')
root="$CLAUDE_PROJECT_DIR"
case "$f" in
  "$root"/dashboard/src/* | "$root"/dashboard/replay/*) ;;
  "$root"/dashboard/package.json|"$root"/DESIGN.md|"$root"/design/tokens.json|"$root"/docs/standards/07-dashboard-deps.json) ;;
  *) exit 0 ;;
esac
cd "$root" || exit 0
out=$(python3 -I scripts/check_frontend.py --files "$f") && exit 0
printf 'Frontend guardrails (DESIGN.md, docs/standards/07-dashboard.md) failed for %s:\n%s\nUse tokens and the allowed layers, or update design/tokens.json and DESIGN.md with a reason.\n' "${f#"$root"/}" "$out" >&2
exit 2
