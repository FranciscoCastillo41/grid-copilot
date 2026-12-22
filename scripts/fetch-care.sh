#!/usr/bin/env bash
# Download CARE to Compare v6 (ADR 0026; 5.5 GB, CC BY-SA 4.0) into data/raw/care/ (gitignored, never edited or unpacked).
set -euo pipefail

url="https://zenodo.org/records/15846963/files/CARE_To_Compare.zip?download=1"
md5="2547b58c21ac8c242d13232860cf500c" # as published on the Zenodo record
dest="data/raw/care/CARE_To_Compare.zip"

cd "$(git rev-parse --show-toplevel)"
mkdir -p "$(dirname "$dest")"
# Resumes a partial download; the final name appears only once the checksum matches.
if [ ! -f "$dest" ]; then
  curl --fail --location --retry 5 --continue-at - --output "$dest.part" "$url"
  actual="$(openssl md5 -r "$dest.part" | cut -d' ' -f1)"
  [ "$actual" = "$md5" ] || { echo "checksum mismatch: $actual, expected $md5. Delete $dest.part and retry." >&2; exit 1; }
  mv "$dest.part" "$dest"
fi
ls -lh "$dest"
