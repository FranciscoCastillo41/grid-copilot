#!/usr/bin/env bash
# PreToolUse(Edit|Write): lockfiles are tool-owned; raw data is immutable.
set -euo pipefail
command -v jq >/dev/null || exit 0
f=$(jq -r '.tool_input.file_path // empty')
case "$f" in
  */data/raw/*)
    echo "data/raw is immutable. Write derived data to data/processed/." >&2; exit 2 ;;
  */Cargo.lock|*/uv.lock|*/go.sum|*/pnpm-lock.yaml)
    echo "Lockfiles are generated. Change the manifest and run cargo/uv/go instead of editing $(basename "$f")." >&2; exit 2 ;;
  */gen/*|*/generated/*)
    echo "Generated code: change the source in contracts/ and regenerate (just gen)." >&2; exit 2 ;;
  */.env|*/.env.*)
    [[ "$f" == *.env.example ]] || { echo "Never write secrets files." >&2; exit 2; } ;;
esac
exit 0
