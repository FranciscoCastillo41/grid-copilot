package incident

import "testing"

func BenchmarkStep(b *testing.B) {
	e, err := New("plant", Params{Line: 1, OpenAfterS: 5, ClearRatio: 0.8, ClearAfterS: 120, HighRatio: 2,
		EvidenceS: 60}, model, nil)
	if err != nil {
		b.Fatal(err)
	}
	b.ReportAllocs()
	i := 0
	for b.Loop() {
		score := 0.5
		if i%600 < 60 {
			score = 1.5
		}
		e.Step(Sample{TS: t0 + int64(i)*1000, Score: score})
		i++
	}
}
