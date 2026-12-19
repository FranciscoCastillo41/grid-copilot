#!/usr/bin/env bash
# SessionStart: stdout is added to Claude's context. Keep it short.
cd "$CLAUDE_PROJECT_DIR" || exit 0
echo "Branch: $(git branch --show-current 2>/dev/null || echo 'no git')"
dirty=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
echo "Uncommitted files: ${dirty:-0}"
[[ -f docs/STATUS.md ]] && { echo "--- docs/STATUS.md ---"; head -n 25 docs/STATUS.md; }
exit 0
