package scorer

import (
	"math/rand/v2"
	"testing"
)

func BenchmarkRawScore(b *testing.B) {
	p := fixtureDir + "pca_scorer.json"
	a, err := LoadArtifact(p, fileSHA(b, p))
	if err != nil {
		b.Fatal(err)
	}
	m, err := NewModel(a)
	if err != nil {
		b.Fatal(err)
	}
	rng := rand.New(rand.NewPCG(1, 2)) //nolint:gosec // bench data
	values := make([]float64, len(a.InputTags))
	for i := range values {
		values[i] = rng.NormFloat64()
	}
	sm := NewSmoother(a.SmoothSeconds)
	b.ReportAllocs()
	for b.Loop() {
		raw, _ := m.Raw(values, 5)
		sm.Push(raw)
	}
}
