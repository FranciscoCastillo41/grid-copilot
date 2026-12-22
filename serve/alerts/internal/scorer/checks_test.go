package scorer

import (
	"math"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

const checksDir = "../../../../contracts/fixtures/check_scorer/21.03/"

func fixtureChecks(t testing.TB) *CheckModel {
	t.Helper()
	p := checksDir + "check_scorer.json"
	a, err := LoadCheckArtifact(p, fileSHA(t, p))
	if err != nil {
		t.Fatal(err)
	}
	return NewCheckModel(a, 2.5)
}

// valve is one check by hand: the position B follows the command A, 2 seconds back and 0 to 100 in training.
func valve() *CheckModel {
	return NewCheckModel(&CheckArtifact{
		InputTags: []string{"other", "A", "B"}, Normal: []TagStatistics{{1, 1}, {50, 5}, {50, 4}},
		LagsS: []int{0, 2}, SmoothSeconds: 1,
		Checks: []Check{{Name: "valve", Loop: "L1", Meaning: "The valve is not where it was told to be", Target: "B",
			Inputs: []CheckInput{{Tag: "A", Centre: 50, Weights: []float64{0, 1}}}, Offset: 50, High: 100, Limit: 2}},
	}, 2.5)
}

func TestAFailedCheckIsNamedWithWhatItExpected(t *testing.T) {
	s := valve().NewStream()
	var last Result
	for _, b := range []float64{50, 50, 50, 50, 44} {
		last = s.Push([]float64{7, 50, b}, 5)
	}
	want := []CheckResult{{Check: "valve", Loop: "L1", Meaning: "The valve is not where it was told to be", Ratio: 3,
		Tag: "B", Value: 44, Expected: 50}}
	if last.Score != 3 || !reflect.DeepEqual(last.Checks, want) {
		t.Fatalf("score %v checks %+v", last.Score, last.Checks)
	}
	if len(last.Top) != 2 || last.Top[0].Tag != "B" || last.Top[1].Tag != "A" || *last.Top[0].NormalStd != 4 {
		t.Fatalf("top tags %+v", last.Top)
	}
}

// TestOnlyChecksOverTheLineAreNamed: an error that is large for a check, but below the alarm line, is not a failure.
func TestOnlyChecksOverTheLineAreNamed(t *testing.T) {
	follow := func(name, target string) Check {
		return Check{Name: name, Loop: name, Meaning: "m", Target: target, High: 100, Limit: 1,
			Inputs: []CheckInput{{Tag: "A", Weights: []float64{1}}}}
	}
	m := NewCheckModel(&CheckArtifact{InputTags: []string{"A", "B", "C"}, Normal: make([]TagStatistics, 3), LagsS: []int{0},
		SmoothSeconds: 1, Checks: []Check{follow("b", "B"), follow("c", "C")}}, 2.5)
	names := func(b, c float64) (out []string) {
		s := m.NewStream()
		s.Push([]float64{50, b, c}, 5)
		for _, r := range s.Push([]float64{50, b, c}, 5).Checks {
			out = append(out, r.Check)
		}
		return out
	}
	if got := names(48, 53); !reflect.DeepEqual(got, []string{"c"}) {
		t.Errorf("one over the line: %v", got)
	}
	if got := names(46, 53); !reflect.DeepEqual(got, []string{"b", "c"}) {
		t.Errorf("both over the line: %v", got)
	}
}

func TestExpectedValuesStopAtTheTrainingRangeUnlessTheTagWentBeyondIt(t *testing.T) {
	for name, c := range map[string]struct{ command, position, score float64 }{
		"valve at its stop":       {120, 100, 0},
		"both beyond the range":   {110, 110, 0},
		"told to open, but stuck": {120, 90, 5},
	} {
		s := valve().NewStream()
		var last Result
		for range 5 {
			last = s.Push([]float64{0, c.command, c.position}, 0)
		}
		if last.Score != c.score {
			t.Errorf("%s: score %v, want %v", name, last.Score, c.score)
		}
	}
}

// TestADroppedReadingGivesNoScoreUntilTheHistoryIsWhole: a hole in the history must not look like a fault, nor
// like a quiet second that would clear an alarm.
func TestADroppedReadingGivesNoScoreUntilTheHistoryIsWhole(t *testing.T) {
	s := valve().NewStream()
	var scored []bool
	for i := range 12 {
		a := 50.0
		if i == 5 {
			a = math.NaN()
		}
		scored = append(scored, !math.IsNaN(s.Push([]float64{math.NaN(), a, 50}, 0).Score)) // "other" is not used
	}
	want := []bool{false, false, false, true, true, false, false, false, false, true, true, true}
	if !reflect.DeepEqual(scored, want) {
		t.Fatalf("scored %v, want %v", scored, want)
	}
}

// TestAStreamResumesExactly: a restart at any second gives the scores an uninterrupted run gives.
func TestAStreamResumesExactly(t *testing.T) {
	m := fixtureChecks(t)
	frame := func(i int) []float64 {
		v := make([]float64, len(m.InputTags()))
		for j, n := range m.Normals() {
			v[j] = n.Mean + n.Std*math.Sin(float64(i*(j%7+1))/9)
		}
		return v
	}
	whole := m.NewStream()
	want := make([]Result, 200)
	for i := range want {
		want[i] = whole.Push(frame(i), 3)
	}
	for _, stop := range []int{0, 1, 40, 60, 61, 62, 63, 64, 65, 100, 130} {
		first := m.NewStream()
		for i := range stop {
			first.Push(frame(i), 0)
		}
		state, err := first.State()
		if err != nil {
			t.Fatal(err)
		}
		second := m.NewStream()
		if err := second.Restore(state); err != nil {
			t.Fatalf("stop at %d: %v", stop, err)
		}
		for i := stop; i < len(want); i++ {
			got := second.Push(frame(i), 3)
			if math.IsNaN(got.Score) != math.IsNaN(want[i].Score) || (got.Score != want[i].Score && !math.IsNaN(got.Score)) {
				t.Fatalf("stop at %d: second %d scored %v, want %v", stop, i, got.Score, want[i].Score)
			}
		}
	}
	another := valve().NewStream()
	another.Push([]float64{0, 1, 2}, 0)
	other, err := another.State()
	if err != nil {
		t.Fatal(err)
	}
	if err := m.NewStream().Restore(other); err == nil {
		t.Fatal("restored the state of another model")
	}
}

func TestLoadCheckArtifactRefuses(t *testing.T) {
	p := checksDir + "check_scorer.json"
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := LoadCheckArtifact(p, strings.Repeat("0", 64)); err == nil {
		t.Fatal("wrong pin accepted")
	}
	for name, edit := range map[string][2]string{
		"schema":        {`"check_scorer.v1"`, `"check_scorer.v2"`},
		"contract":      {`"contract_version": "1.0.0"`, `"contract_version": "2.0.0"`},
		"smooth":        {`"smooth_seconds": 3`, `"smooth_seconds": 0`},
		"unknown field": {`"smooth_seconds": 3`, `"smooth_seconds": 3, "surprise": 1`},
		"unknown tag":   {`"target": "P1_PCV01D"`, `"target": "P9_NONE"`},
		"no meaning":    {`"meaning": "The outflow`, `"meaning": "", "loop": "x", "name": "y", "meanin`},
		"lags":          {`"lags_s": [`, `"lags_s": [7,`},
		"negative lag":  {`"lags_s": [`, `"lags_s": [-1,`},
	} {
		s := strings.Replace(string(b), edit[0], edit[1], 1)
		if s == string(b) {
			t.Fatalf("%s: edit did not apply", name)
		}
		q := filepath.Join(t.TempDir(), "a.json")
		if err := os.WriteFile(q, []byte(s), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadCheckArtifact(q, fileSHA(t, q)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func BenchmarkChecksPush(b *testing.B) {
	m := fixtureChecks(b)
	values := make([]float64, len(m.InputTags()))
	for i, n := range m.Normals() {
		values[i] = n.Mean
	}
	s := m.NewStream()
	b.ReportAllocs()
	for b.Loop() {
		s.Push(values, 5)
	}
}
