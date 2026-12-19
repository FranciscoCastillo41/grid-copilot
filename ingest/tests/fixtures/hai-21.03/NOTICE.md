# HAI 21.03 fixture slices

- `train1.csv.gz`: header + the first 600 rows (10 minutes) of `hai-21.03/train1.csv.gz`.
- `test1.csv.gz`: header + rows 1901–2500 (10 minutes) of `hai-21.03/test1.csv.gz`; 192 of those seconds are labelled as an attack.
- `expected/*.manifest.json`: golden manifests produced by `hai-ingest` from these slices.

Source: HAI dataset, <https://github.com/icsdataset/hai> (commit `2a814ce`), by the Affiliated Institute of ETRI.
Licence: [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). These slices are unmodified apart from trimming, and are shared under the same licence.
