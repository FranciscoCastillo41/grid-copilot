#!/usr/bin/env bash
# PostToolUse(Edit|Write): format the touched file so diffs stay clean, then run the frontend guardrails on it
# (ADR 0020) after formatting, never in parallel with it. Only the guardrails can block.
command -v jq >/dev/null || exit 0
input=$(cat)
f=$(jq -r '.tool_input.file_path // empty' <<<"$input")
[[ -f "$f" ]] || exit 0
case "$f" in
  *.rs) command -v rustfmt >/dev/null && rustfmt --edition 2024 "$f" 2>/dev/null ;;
  *.py) if command -v ruff >/dev/null; then ruff format -q "$f"; ruff check -q --fix "$f" >/dev/null 2>&1
        elif command -v uv >/dev/null; then uv run --quiet ruff format -q "$f" 2>/dev/null; fi ;;
  *.go) if command -v goimports >/dev/null; then goimports -w "$f"; else command -v gofmt >/dev/null && gofmt -w "$f"; fi ;;
  *.ts|*.tsx|*.css|*.json) d="$CLAUDE_PROJECT_DIR/dashboard"; [[ "$f" == "$d"/* && -x "$d/node_modules/.bin/biome" ]] && (cd "$d" && node_modules/.bin/biome check --write "$f" >/dev/null 2>&1) ;;
  *.proto) command -v buf >/dev/null && buf format -w "$f" 2>/dev/null ;;
esac
bash "$(dirname "$0")/frontend-guard.sh" <<<"$input"
