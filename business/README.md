# business: Phase 6 business case

Works out what the copilot costs, what it could save and how sure we are, from the committed eval reports.
Standard: [`docs/standards/06-business-case.md`](../docs/standards/06-business-case.md). Decisions:
[ADR 0021](../docs/adr/0021-business-case-model.md).

| File | What |
|---|---|
| [`business-case.md`](business-case.md) | The one-page case (generated) |
| [`appendix.md`](appendix.md) | Assumptions, sources, method (generated) |
| [`demo-script.md`](demo-script.md) | A five-minute walkthrough of the stack |
| `templates/` | The words. Numbers are `{{placeholders}}` |
| `src/grid_business/inputs.py` | Every input, its range and its source |
| `src/grid_business/evidence.py` | Reads detector results from `evals/results/` |
| `src/grid_business/model.py` | Cost, value, sensitivity, break-even |

```bash
just business         # regenerate the documents after changing an input, a template or an eval report
just check-business   # lint, types, tests; fails when a document no longer matches the model
```

**Consumes** the eval reports of runs on HAI 21.03, 22.04 and 23.05 and of the two wind turbine tests. **Produces** documents only. Standard library
only, no network. **Limits:** ranges are judgement, not statistics; see the appendix.
