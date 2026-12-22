package incident

import (
	"encoding/json"
	"os"
	"testing"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
)

const goldenDir = "../../../../contracts/fixtures/alert/"

// TestAlertGolden: the producer side of alert.v1. The engine's events for a fixed input must equal the
// committed fixtures byte for byte (UPDATE_GOLDEN=1 rewrites them); contracts/python validates the same files
// against contracts/alert/alert.schema.json.
func TestAlertGolden(t *testing.T) {
	ref := ModelRef{
		ArtifactSHA256: "2c69d04abf3786cc21555d14fe502374f907b01447455a9770e0728ad56a7b82",
		ParamsSHA256:   "45030e1a923a5d38da49de428e75ae9a008de696b4e71d3a6be3c56521677d53",
		FrozenRunID:    "hai-21.03-20261219T222456Z", DatasetVersion: "21.03", K: 0.7937005259840997, Anchor: 3.720572698892121,
	}
	e, err := New("plant-01", Params{Line: 2.95, OpenAfterS: 2, ClearRatio: 0.8, ClearAfterS: 2, HighRatio: 2, EvidenceS: 4},
		ref, nil)
	if err != nil {
		t.Fatal(err)
	}
	top := []scorer.Contribution{
		{Tag: "P1_FT03", Z: 7.5, Value: new(412.5), NormalMean: new(310.25), NormalStd: new(12.5)},
		{Tag: "P1_LIT01", Z: 2.25, Value: new(455.0), NormalMean: new(470.5), NormalStd: new(6.25)},
	}
	checks := []scorer.CheckResult{{Check: "outflow", Loop: "P1-FC", Meaning: "The outflow reading does not match the valve opening",
		Ratio: 7.5, Tag: "P1_FT03", Value: 412.5, Expected: 311.75}}
	var all []Event
	for i, s := range []float64{1, 3, 3.5, 6.5, 2.5, 1, 1} {
		evs, _ := e.Step(Sample{TS: 1_594_103_500_000 + int64(i)*1000, Score: s, Top: top, Checks: checks})
		all = append(all, evs...)
	}
	api := func(kind Kind, ts int64, operator, note, verdict, client string, explanation string) Event {
		ev := Event{
			Schema: AlertSchema, IncidentID: all[0].IncidentID, Kind: kind, Plant: "plant-01", TS: ts,
			StartTS: all[0].StartTS, Severity: High, Score: scorer.NullFloat(0), Peak: 6.5, Line: 2.95,
			Operator: operator, Note: note, Verdict: verdict, Client: client, Model: ref,
			TraceID: TraceID(all[0].IncidentID, kind, ts),
		}
		if explanation != "" {
			ev.Explanation = json.RawMessage(explanation)
		}
		return ev
	}
	all = append(all,
		api(Acknowledged, 1_594_103_530_000, "operator-1", "valve P1_FCV03 checked", "unsure", "console", ""),
		api(Explained, 1_594_103_531_000, "", "", "", "copilot",
			`{"schema":"explanation.v1","summary":"P1_FT03 read 412.5 against a normal 310.25 +/- 12.5."}`),
		api(Verdict, 1_594_103_590_000, "operator-1", "flow meter fine; FCV03 command changed", "real", "console", ""),
		api(Resolved, 1_594_103_650_000, "operator-1", "work order 4411 raised", "", "console", ""),
	)
	for _, ev := range all {
		b, err := json.MarshalIndent(ev, "", "  ")
		if err != nil {
			t.Fatal(err)
		}
		b = append(b, '\n')
		path := goldenDir + string(ev.Kind) + ".json"
		if os.Getenv("UPDATE_GOLDEN") == "1" {
			if err := os.WriteFile(path, b, 0o600); err != nil {
				t.Fatal(err)
			}
		}
		want, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if string(want) != string(b) {
			t.Fatalf("%s differs from the engine's output:\n%s", path, b)
		}
		var back Event
		if err := json.Unmarshal(want, &back); err != nil || back.IncidentID != ev.IncidentID {
			t.Fatalf("%s does not round-trip: %v", path, err)
		}
	}
	if len(all) != 7 {
		t.Fatalf("expected opened, escalated, cleared and four API events; got %d events", len(all))
	}
}
