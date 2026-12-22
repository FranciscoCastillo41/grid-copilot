#!/usr/bin/env bash
# Download Hill of Towie v2 (ADR 0027; 10 GB, CC BY 4.0), 2016 to 2022, into data/raw/hot/ (gitignored, never edited).
set -euo pipefail

record="https://zenodo.org/api/records/20204946"
dest="data/raw/hot"
files=(README.md Hill_of_Towie_turbine_metadata.csv Hill_of_Towie_turbine_fields_description.csv
  Hill_of_Towie_alarms_description.csv Hill_of_Towie_AeroUp_install_dates.csv Hill_of_Towie_ShutdownDuration.zip
  2016.zip 2017.zip 2018.zip 2019.zip 2020.zip 2021.zip 2022.zip)

cd "$(git rev-parse --show-toplevel)"
mkdir -p "$dest"
published="$(curl --fail --silent --location "$record")"
for file in "${files[@]}"; do
  [ -f "$dest/$file" ] && continue
  # Resumes a partial download; the final name appears only once the published checksum matches.
  curl --fail --location --retry 5 --continue-at - --output "$dest/$file.part" "$record/files/$file/content"
  md5="$(python3 -c 'import json, sys
print(next(f["checksum"].split(":")[1] for f in json.load(sys.stdin)["files"] if f["key"] == sys.argv[1]))' "$file" <<<"$published")"
  actual="$(openssl md5 -r "$dest/$file.part" | cut -d' ' -f1)"
  [ "$actual" = "$md5" ] || { echo "checksum mismatch for $file. Delete $dest/$file.part and retry." >&2; exit 1; }
  mv "$dest/$file.part" "$dest/$file"
done
ls -lh "$dest"
