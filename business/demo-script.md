# Five-minute demo

Everything runs on a laptop from files in this repository. It replays one synthetic plant and
ten minutes of the HAI testbed at 100 times real speed.

**Before you start** (once): `just setup`, then `mkdir -p data/alerts`. For minute 4, set `ANTHROPIC_API_KEY`. Delete
`data/alerts/fixture.db*` between rehearsals, or the replay resumes where it stopped.

| Minute | Show | Say |
|---|---|---|
| 0–1 | The diagram in the [business case](business-case.md) | "Plants lose money when equipment fails without warning. This reads the sensors, spots readings that stop fitting together, and explains them. It can never touch the plant." |
| 1–2 | `just alerts`, then in a second terminal `curl -N localhost:8080/stream` | "Each line is one event. An incident opens once and closes once, however many seconds are abnormal." |
| 2–3 | `curl -s 'localhost:8080/incidents?plant=synthetic-01' \| jq '.incidents[0] \| {id, severity, peak_score, line, evidence: .evidence.top_tags}'` | "This plant is synthetic, and we injected this disturbance. The alert names the sensors that stopped fitting, with their readings and normal bands." |
| 3–4 | `cd copilot && uv run copilot explain configs/anthropic.yaml <id>` | "The model writes the explanation, and code checks every number against the source. If a number cannot be traced, the operator gets the raw alert instead." |
| 4–5 | Results and break-even points in the [business case](business-case.md) | "On test releases it had never seen, the catch rate fell. So the honest answer is a pilot, and these are the numbers it has to hit." |

**Do not present the `hai-test1` incident as a caught attack.** The committed sample model is fitted on ten minutes of
data, so it alarms from the first second, before the staged attack begins. To show real detection, use the full model:
`just fetch-hai`, `just ingest`, `just checks-parity`, then `just alerts artifacts/serving/hai-21.03-checks-alerts.json`.

**No model key?** Show [`explanation.v1`'s example](../contracts/fixtures/explanation/llm.json) and say it is a fixture.

**Likely questions**

- *Why not just quote your best result?* It came from the release the rules were tuned on. A real plant will differ
  from the test data at least as much as the later releases did.
- *Can it stop an attack?* No. It tells a person, who decides. That is a design rule, tested in code.
- *Does our data leave the site?* In the setup priced here, each alert's tag names and readings go to a hosted model. The
  copilot can use an open model on your own server instead; that server is an extra cost.
