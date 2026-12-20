#!/usr/bin/env bash
# Download HAI 22.04 from the Kaggle mirror into data/raw/hai-kaggle/hai-22.04/ (gitignored, never edited) and
# check every file against the SHA-256 that upstream's Git LFS pointers record (scripts/hai-22.04.sha256), so the
# mirror is proven byte-identical to icsdataset/hai. Used because the upstream LFS bandwidth budget is spent.
#
#   scripts/fetch-hai-kaggle.sh        # needs a Kaggle API token in ~/.kaggle/kaggle.json (or KAGGLE_* env)
set -euo pipefail

dataset="icsdataset/hai-security-dataset"
dir="hai-22.04"
cd "$(git rev-parse --show-toplevel)"
dest="data/raw/hai-kaggle/$dir"
sums="$PWD/scripts/hai-22.04.sha256"
mkdir -p "$dest"

kaggle() { if command -v kaggle >/dev/null; then command kaggle "$@"; else uvx kaggle "$@"; fi; }

while read -r _ file; do
  if [ -f "$dest/$file" ]; then continue; fi
  echo "downloading $dir/$file"
  kaggle datasets download "$dataset" -f "$dir/$file" -p "$dest" --quiet
  if [ -f "$dest/$file.zip" ]; then
    unzip -q -o "$dest/$file.zip" -d "$dest" && rm "$dest/$file.zip"
  fi
  [ -f "$dest/$file" ] || { echo "Kaggle did not deliver $dir/$file; check the file list at https://www.kaggle.com/datasets/$dataset" >&2; exit 1; }
done < "$sums"

(cd "$dest" && shasum -a 256 -c "$sums") || { echo "checksum mismatch: the mirror differs from upstream" >&2; exit 1; }
echo "HAI 22.04 is in $dest (verified against upstream LFS SHA-256)"
