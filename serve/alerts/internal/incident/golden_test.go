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
	top := []scorer.Contribution{{Tag: "P1_FT03", Z: 7.5}, {Tag: "P1_LIT01", Z: 2.25}}
	var all []Event
	for i, s := range []float64{1, 3, 3.5, 6.5, 2.5, 1, 1} {
		evs, _ := e.Step(Sample{TS: 1_594_103_500_000 + int64(i)*1000, Score: s, Top: top})
		all = append(all, evs...)
	}
	all = append(all, Event{
		Schema: AlertSchema, IncidentID: all[0].IncidentID, Kind: Acknowledged, Plant: "plant-01", TS: 1_594_103_530_000,
		StartTS: all[0].StartTS, Severity: High, Score: scorer.NullFloat(0), Peak: 6.5, Line: 2.95,
		Operator: "operator-1", Note: "valve P1_FCV03 checked", Verdict: "real", Model: ref,
	})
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
	if len(all) != 4 {
		t.Fatalf("expected opened, escalated, cleared, acknowledged; got %d events", len(all))
	}
}
