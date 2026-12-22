package parity

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"testing"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/source"
)

const (
	golden  = "../../../../contracts/fixtures/pca_scorer/21.03/"
	fixture = "../../../../contracts/fixtures/sensor_frame/21.03/"
)

func sha(t *testing.T, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

// TestFixtureParity is the live-vs-offline guarantee on committed data: the Go scorer reproduces the Python
// scores of the fixture-fitted PCA on test1, and the incident engine in parity mode reproduces Python's alarm
// runs at both the frozen line (k x anchor) and the fixed test line.
func TestFixtureParity(t *testing.T) {
	art, err := scorer.LoadArtifact(golden+"pca_scorer.json", sha(t, golden+"pca_scorer.json"))
	if err != nil {
		t.Fatal(err)
	}
	frozen, err := scorer.LoadFrozen(golden+"frozen_params.json", sha(t, golden+"frozen_params.json"))
	if err != nil {
		t.Fatal(err)
	}
	var lines struct {
		Frozen float64 `json:"frozen"`
		Test   float64 `json:"test"`
	}
	b, err := os.ReadFile(golden + "test1_reference.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(b, &lines); err != nil {
		t.Fatal(err)
	}
	line := frozen.K * art.Anchor
	if d := line - lines.Frozen; d > 1e-12 || d < -1e-12 {
		t.Fatalf("frozen line %v (k=%v x anchor=%v) differs from the reference %v", line, frozen.K, art.Anchor,
			lines.Frozen)
	}
	m, err := scorer.NewModel(art)
	if err != nil {
		t.Fatal(err)
	}
	src, err := source.OpenReplay("fixture", fixture+"test1", "21.03", m.InputTags(), 0)
	if err != nil {
		t.Fatal(err)
	}
	scored, err := Score(context.Background(), m, src)
	if err != nil {
		t.Fatal(err)
	}
	ref, err := ReadReference(golden + "test1_reference.csv")
	if err != nil {
		t.Fatal(err)
	}
	rep, err := Compare(scored, ref, []float64{line, lines.Test}, 1e-9)
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("%d s, max abs diff %.3g, max rel diff %.3g, runs at test line: %d", rep.Seconds, rep.MaxAbsDiff,
		rep.MaxRelDiff, len(rep.PythonSpans[1]))
	if !rep.OK() {
		t.Fatalf("parity failed: scores ok=%v spans ok=%v\ngo     %v\npython %v", rep.ScoreOK, rep.SpansOK,
			rep.GoSpans, rep.PythonSpans)
	}
	if len(rep.PythonSpans[1]) < 2 {
		t.Fatalf("the test line gives %d runs; the fixture no longer exercises grouping", len(rep.PythonSpans[1]))
	}
}

// TestFixtureParityOfTheChecks is the same guarantee for the control checks: Python's scores, and its alarm runs
// at the frozen line.
func TestFixtureParityOfTheChecks(t *testing.T) {
	dir := "../../../../contracts/fixtures/check_scorer/21.03/"
	art, err := scorer.LoadCheckArtifact(dir+"check_scorer.json", sha(t, dir+"check_scorer.json"))
	if err != nil {
		t.Fatal(err)
	}
	frozen, err := scorer.LoadChecksFrozen(dir+"frozen_checks.json", sha(t, dir+"frozen_checks.json"))
	if err != nil {
		t.Fatal(err)
	}
	m := scorer.NewCheckModel(art, frozen.Line)
	src, err := source.OpenReplay("fixture", fixture+"test1", "21.03", m.InputTags(), 0)
	if err != nil {
		t.Fatal(err)
	}
	scored, err := Score(context.Background(), m, src)
	if err != nil {
		t.Fatal(err)
	}
	ref, err := ReadReference(dir + "test1_reference.csv")
	if err != nil {
		t.Fatal(err)
	}
	rep, err := Compare(scored, ref, []float64{frozen.Line}, 1e-9)
	if err != nil {
		t.Fatal(err)
	}
	if !rep.OK() || len(rep.PythonSpans[0]) < 2 {
		t.Fatalf("scores ok=%v (max rel diff %.3g)\ngo     %v\npython %v", rep.ScoreOK, rep.MaxRelDiff, rep.GoSpans,
			rep.PythonSpans)
	}
}
