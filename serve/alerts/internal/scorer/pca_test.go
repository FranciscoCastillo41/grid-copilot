package scorer

import "testing"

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
