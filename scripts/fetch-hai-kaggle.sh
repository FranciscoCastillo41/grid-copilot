#!/usr/bin/env bash
# Put HAI 22.04 into data/raw/hai-kaggle/hai-22.04/ (gitignored, never edited) and check
# every file against the SHA-256 that upstream's Git LFS pointers record (scripts/hai-22.04.sha256), so
# any mirror is proven byte-identical to icsdataset/hai.
#
#   scripts/fetch-hai-kaggle.sh
#
# It first tries upstream itself through GitHub's media host, which served all 10 files on 2026-12-22.
# Failing that, it uses the Kaggle CLI if it is on PATH (with a token in ~/.kaggle/kaggle.json). Without it, download the `hai-22.04` folder of https://www.kaggle.com/datasets/icsdataset/hai-security-dataset by hand into the
# directory above and re-run: the script then only verifies.
set -euo pipefail

dataset="icsdataset/hai-security-dataset"
dir="hai-22.04"
cd "$(git rev-parse --show-toplevel)"
dest="data/raw/hai-kaggle/$dir"
sums="$PWD/scripts/hai-22.04.sha256"
mkdir -p "$dest"

have_cli=false
if type -P kaggle >/dev/null; then have_cli=true; fi

# The list is read on fd 3 so nothing the CLI reads from stdin can swallow its lines.
while read -r _ file <&3; do
  [ -f "$dest/$file" ] && continue
  media="https://media.githubusercontent.com/media/icsdataset/hai/master/$dir/$file"
  if curl -fsSL --retry 3 -o "$dest/$file.part" "$media" </dev/null; then
    mv "$dest/$file.part" "$dest/$file"
    continue
  fi
  rm -f "$dest/$file.part"
  if ! $have_cli; then
    echo "missing $dest/$file and no kaggle CLI on PATH: download the $dir folder from Kaggle into $dest, then re-run" >&2
    exit 1
  fi
  echo "downloading $dir/$file"
  kaggle datasets download "$dataset" -f "$dir/$file" -p "$dest" --quiet </dev/null
  if [ -f "$dest/$file.zip" ]; then
    unzip -q -o "$dest/$file.zip" -d "$dest" </dev/null && rm "$dest/$file.zip"
  fi
  [ -f "$dest/$file" ] || { echo "Kaggle did not deliver $dir/$file; check the file list at https://www.kaggle.com/datasets/$dataset" >&2; exit 1; }
done 3< "$sums"

bad=$(cd "$dest" && shasum -a 256 -c "$sums" 2>/dev/null | grep -v ': OK$' || true)
if [ -n "$bad" ]; then
  echo "these files differ from upstream (an interrupted download, or a different mirror). Delete them and re-run:" >&2
  echo "$bad" >&2
  exit 1
fi
echo "HAI 22.04 is in $dest (all 10 files verified against upstream LFS SHA-256)"
