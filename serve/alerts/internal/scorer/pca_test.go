package scorer

import (
	"math"
	"testing"
)

// TestContributionsNameTheRightTag: the frame's order is not the model's, and a constant tag the model dropped
// comes first, so each top tag's reading and normal band must follow the model-to-frame index, not position.
func TestContributionsNameTheRightTag(t *testing.T) {
	a := &Artifact{InputTags: []string{"C_const", "B", "A"}, Tags: []string{"A", "B"}, ResidualScale: []float64{1, 1}}
	a.Normaliser.Mean, a.Normaliser.Std = []float64{10, 100}, []float64{1, 10}
	a.PCA.Mean = []float64{0, 0} // no components: the residual is z itself
	m, err := NewModel(a)
	if err != nil {
		t.Fatal(err)
	}
	// A reads 13 (z 3), B reads 120 (z 2), C reads 7 but is not used.
	score, top := m.Raw([]float64{7, 120, 13}, 2)
	if score != 3 || len(top) != 2 {
		t.Fatalf("score %v top %+v", score, top)
	}
	want := []struct {
		tag             string
		z, v, mean, std float64
	}{{"A", 3, 13, 10, 1}, {"B", 2, 120, 100, 10}}
	for i, w := range want {
		c := top[i]
		if c.Tag != w.tag || c.Z != w.z || *c.Value != w.v || *c.NormalMean != w.mean || *c.NormalStd != w.std {
			t.Errorf("top %d: got %s z=%v value=%v mean=%v std=%v, want %+v", i, c.Tag, c.Z, *c.Value,
				*c.NormalMean, *c.NormalStd, w)
		}
	}
}

func TestSmootherHasNoScoreForAMissingOrOverflowingSecond(t *testing.T) {
	s := NewSmoother(3)
	for i, c := range []struct{ raw, want float64 }{
		{3, 3}, {5, 4}, {math.NaN(), math.NaN()}, {7, 6}, // the missing second is left out of the next mean
		{math.MaxFloat64, math.MaxFloat64 / 2}, {math.MaxFloat64, math.NaN()}, {1, math.NaN()}, {1, math.MaxFloat64 / 3},
		{1, 1},
	} {
		got := s.Push(c.raw)
		if math.IsNaN(got) != math.IsNaN(c.want) || math.Abs(got-c.want) > 1e-9*c.want {
			t.Errorf("second %d: %v, want %v", i, got, c.want)
		}
	}
}

func TestArtifactRefusesNumbersItCannotScoreWith(t *testing.T) {
	good := func() *Artifact {
		a := &Artifact{SchemaVersion: SchemaVersion, ContractVersion: "1.0.0", Detector: "pca", InputTags: []string{"A", "B"},
			Tags: []string{"A", "B"}, ResidualScale: []float64{1, 1}, SmoothSeconds: 1, Anchor: 1}
		a.Normaliser.Mean, a.Normaliser.Std = []float64{0, 0}, []float64{1, 1}
		a.PCA.Mean, a.PCA.Components = []float64{0, 0}, [][]float64{{1, 0}}
		return a
	}
	if err := good().validate(); err != nil {
		t.Fatal(err)
	}
	for name, spoil := range map[string]func(*Artifact){
		"std 0":           func(a *Artifact) { a.Normaliser.Std[1] = 0 },
		"scale 0":         func(a *Artifact) { a.ResidualScale[1] = 0 },
		"short component": func(a *Artifact) { a.PCA.Components[0] = []float64{1} },
	} {
		a := good()
		spoil(a)
		if a.validate() == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
