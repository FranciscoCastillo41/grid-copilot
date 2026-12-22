# Serving parity on full HAI data

## Control checks (ADR 0030), 2026-12-22

`just checks-parity <version> <split>` fits the checks on a release's normal days, exports them, and compares the service with
Python on every second: the score, and the runs of seconds above the frozen line (2.5). The hold is tested separately
(`TestControlChecksRunAsTested`). No label is read.

| Release | Test files | Seconds | Max relative score diff | Runs Go / Python | Identical |
|---|---|---|---|---|---|
| 21.03 | 5 | 402,005 | 6.0e-12 | 144 / 144 | yes |
| 22.04 | 4 | 361,200 | 1.0e-11 | 107 / 107 | yes |
| 23.05 | 2 | 284,400 | 1.6e-11 | 221 / 221 | yes |

Total: 1,047,605 seconds, 472 of 472 runs identical. The relative tolerance is 1e-9. Rule: `evals/frozen/hai-checks.json`.

## PCA

The Go alert service against the Python reference, on every second of real HAI test files (ADR 0011 follow-up).
`grid-model export-pca` fits the PCA exactly as Phase 3 did; `alerts parity` replays the split through the
service's scorer and compares every smoothed score and every alarm run at the frozen line `k × anchor`.

### HAI 21.03, 2026-12-21

| Item | Value |
|---|---|
| Code | git `2c8cefc111367b0ea7feeeafddc8eb60125b38ee` (clean tree) |
| Artifact (`pca_scorer.v1`) sha256 | `65a938283cb50f0ea9c6230de8bd5ecbcedc0f6869cdc3749a947f297f83a80d` |
| Frozen params | `evals/frozen/hai-21.03.json`, file sha256 `d60bb398967627751a5fb22c360ba8ec31700d9be7119579feeb7834e3f0d0e0`, run `hai-21.03-20261219T222456Z` |
| Anchor | 23.7568702763092, equal to Phase 3's PCA anchor in `evals/results/hai-21.03-validation.json` |
| Line (`k × anchor`) | 18.855840434042637 |
| Machine | cloud VM, x86_64, 4 vCPU, Go 1.27.5, Python 3.12 |
| Command | `just alerts-parity 21.03 <split>` |

| Split | Seconds | Max abs score diff | Max relative score diff | Alarm runs Go / Python | Identical |
|---|---|---|---|---|---|
| test1 | 43,201 | 5.26e-12 | 3.15e-12 | 4 / 4 | yes |
| test2 | 118,801 | 2.17e-11 | 1.40e-11 | 22 / 22 | yes |
| test3 | 108,001 | 2.02e-11 | 1.31e-11 | 12 / 12 | yes |
| test4 | 39,601 | 1.04e-11 | 4.88e-12 | 14 / 14 | yes |
| test5 | 92,401 | 2.23e-11 | 1.54e-11 | 16 / 16 | yes |

Total: 402,005 seconds, 68 of 68 alarm runs identical. The relative tolerance is 1e-9. Parity reads no labels;
test2 and test4 are Phase 3 validation files and the rest held-out, which does not matter for a parity check.

The artifact's sha256 changes with the git SHA in its provenance, so a re-run on another commit pins a different
hash with the same numbers.
