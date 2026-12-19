#!/usr/bin/env bash
# Download one HAI release into data/raw/hai/ (gitignored, never edited).
#
#   scripts/fetch-hai.sh            # HAI 21.03 (plain git, ~180 MB)
#   scripts/fetch-hai.sh 23.05      # HAI 23.05 (needs `git lfs`, ~1 GB)
#
# Only the requested folder is checked out (sparse, shallow clone).
set -euo pipefail

version="${1:-21.03}"
repo="https://github.com/icsdataset/hai"
dest="data/raw/hai"
dir="hai-${version}"

cd "$(git rev-parse --show-toplevel)"

if [ ! -d "$dest/.git" ]; then
  mkdir -p "$(dirname "$dest")"
  GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1 --filter=blob:none --sparse "$repo" "$dest"
fi
git -C "$dest" sparse-checkout add "$dir"

if git -C "$dest" check-attr filter -- "$dir/x" | grep -q "lfs"; then
  command -v git-lfs >/dev/null || { echo "HAI $version is stored with Git LFS: install it (brew install git-lfs) and re-run." >&2; exit 1; }
  git -C "$dest" lfs pull --include "$dir/*"
fi

echo "HAI $version is in $dest/$dir (source commit $(git -C "$dest" rev-parse --short HEAD))"
ls -lh "$dest/$dir"
