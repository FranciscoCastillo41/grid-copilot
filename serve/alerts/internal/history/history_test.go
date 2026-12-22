package history

import (
	"math"
	"math/rand/v2"
	"slices"
	"sync"
	"testing"
)

var nan = math.NaN()

// fill appends n seconds from t0; tag 0 counts up from 0, tag 1 is constant.
func fill(w *Window, t0 int64, n int) {
	for i := range n {
		w.Append(t0+int64(i)*1000, float64(i)/10, []float64{float64(i), 7})
	}
}

func same(a, b []float32) bool {
	return slices.EqualFunc(a, b, func(x, y float32) bool { return x == y || (x != x && y != y) })
}

func TestReadEverySecond(t *testing.T) {
	w := New(3600)
	fill(w, 10_000, 5)
	r := w.Read(Query{From: 11_000, To: 13_000, Tags: []int{1, 0}, MaxPoints: 100})
	if r.StartTS != 11_000 || r.StepS != 1 {
		t.Fatalf("grid %+v", r)
	}
	if !same(r.Score.Min, []float32{0.1, 0.2, 0.3}) || !same(r.Tags[0].Max, []float32{7, 7, 7}) ||
		!same(r.Tags[1].Min, []float32{1, 2, 3}) || !same(r.Tags[1].Max, []float32{1, 2, 3}) {
		t.Fatalf("readings %+v", r)
	}
}

// TestSpikeSurvives: a one-second spike in an hour is still there in 60 points.
func TestSpikeSurvives(t *testing.T) {
	w := New(3600)
	for i := range 3600 {
		v := 1.0
		if i == 1801 {
			v = 99
		}
		w.Append(int64(i)*1000, 0, []float64{v})
	}
	r := w.Read(Query{From: 0, To: 3_599_000, Tags: []int{0}, MaxPoints: 61})
	if r.StepS != 60 || len(r.Tags[0].Max) != 60 || r.Tags[0].Max[30] != 99 || r.Tags[0].Min[30] != 1 {
		t.Fatalf("step %d, %d points", r.StepS, len(r.Tags[0].Max))
	}
}

// TestGapsAndMissing: a second that never arrived and a tag that was missing are both NaN, never 0 or a guess.
func TestGapsAndMissing(t *testing.T) {
	w := New(3600)
	w.Append(1_000, 0.5, []float64{1})
	w.Append(2_000, nan, []float64{nan})
	w.Append(5_000, 0.7, []float64{4})
	r := w.Read(Query{From: 0, To: 60_000, Tags: []int{0}, MaxPoints: 10})
	n := float32(nan)
	if !same(r.Tags[0].Min, []float32{1, n, n, n, 4}) || !same(r.Score.Max, []float32{0.5, n, n, n, 0.7}) {
		t.Fatalf("%+v", r)
	}
}

func TestWindowDropsOldReadings(t *testing.T) {
	const window, n = 1800, 10_000
	w := New(window)
	if w.Newest() != 0 {
		t.Fatal("a new window holds nothing")
	}
	seen := map[*chunk]bool{}
	for i := range n {
		w.Append(int64(i)*1000, 0, []float64{float64(i)})
		seen[w.chunks[len(w.chunks)-1]] = true
	}
	r := w.Read(Query{From: 0, To: math.MaxInt64, Tags: []int{0}, MaxPoints: 2 * window})
	if held := (r.Newest-r.Oldest)/1000 + 1; r.Newest != (n-1)*1000 || held < window || held > window+chunkRows {
		t.Fatalf("holds %d s (%d..%d)", held, r.Oldest, r.Newest)
	}
	if got := r.Tags[0].Max; got[len(got)-1] != n-1 || got[0] != float32(r.Oldest/1000) {
		t.Fatalf("reads %v..%v", got[0], got[len(got)-1])
	}
	if len(seen) > window/chunkRows+2 { // the window's blocks, one partly expired and one spare
		t.Fatalf("%d blocks were allocated: old ones are not reused", len(seen))
	}
}

// TestLongOutageEmptiesTheWindow: after a silence longer than the window only the new reading is held.
func TestLongOutageEmptiesTheWindow(t *testing.T) {
	w := New(60)
	fill(w, 0, 2000)
	w.Append(100_000_000, 1, []float64{5, 5})
	r := w.Read(Query{From: 0, To: 200_000_000, Tags: []int{1}, MaxPoints: 100})
	if r.Oldest != 100_000_000 || r.Newest != r.Oldest || !same(r.Tags[0].Min, []float32{5}) {
		t.Fatalf("%+v", r)
	}
}

func TestNothingInRange(t *testing.T) {
	off := New(0)
	fill(off, 0, 10)
	on := New(60)
	fill(on, 100_000, 10)
	for name, r := range map[string]Result{
		"turned off": off.Read(Query{From: 0, To: 10_000, Tags: []int{0}, MaxPoints: 10}),
		"before":     on.Read(Query{From: 0, To: 99_000, Tags: []int{0}, MaxPoints: 10}),
		"after":      on.Read(Query{From: 110_000, To: 120_000, Tags: []int{0}, MaxPoints: 10}),
	} {
		if len(r.Score.Min) != 0 || len(r.Tags) != 1 || len(r.Tags[0].Min) != 0 {
			t.Errorf("%s: %+v", name, r)
		}
	}
}

// TestGridInvariants: never more points than asked for, the whole range covered, steps on whole multiples, and the
// same step length when the range slides (a live chart).
func TestGridInvariants(t *testing.T) {
	check := func(from, to, limit int64) int64 {
		step, start, n := grid(from, to, limit)
		if n < 1 || n > limit || start > from || start%step != 0 || step%1000 != 0 ||
			start+n*step <= to || start+(n-1)*step > to {
			t.Fatalf("grid(%d, %d, %d) = %d %d %d", from, to, limit, step, start, n)
		}
		return step
	}
	check(800_000_000_000, 1_600_000_000_000, 2)
	check(1<<45, 1<<46, 2)
	r := rand.New(rand.NewPCG(1, 2))
	for range 20_000 {
		from, limit := r.Int64N(1<<41), 2+r.Int64N(2000)
		to := from + r.Int64N(1<<r.IntN(42)+1)
		step := check(from, to, limit)
		slide := 1000 * r.Int64N(5000)
		if again := check(from+slide, to+slide, limit); again != step {
			t.Fatalf("range %d..%d in %d points: step %d, then %d after sliding %d ms", from, to, limit, step, again, slide)
		}
	}
}

// TestReadWhileAppending runs under -race: the API reads while the plant's worker appends and blocks are reused.
func TestReadWhileAppending(t *testing.T) {
	w := New(600)
	var wg sync.WaitGroup
	wg.Go(func() { fill(w, 0, 20_000) })
	for range 200 {
		newest := w.Newest()
		r := w.Read(Query{From: newest - 600_000, To: newest, Tags: []int{0, 1}, MaxPoints: 100})
		for i, v := range r.Tags[1].Max {
			if v == v && v != 7 {
				t.Fatalf("step %d: tag 1 read %v, want 7", i, v)
			}
		}
	}
	wg.Wait()
}

func BenchmarkAppend(b *testing.B) {
	w, row := New(4*3600), make([]float64, 79)
	b.ReportAllocs()
	for i := 0; b.Loop(); i++ {
		w.Append(int64(i)*1000, 1, row)
	}
}

// BenchmarkReadFourHours is the widest chart: every second held, eight tags, 600 points.
func BenchmarkReadFourHours(b *testing.B) {
	w, row := New(4*3600), make([]float64, 79)
	for i := range 4 * 3600 {
		w.Append(int64(i)*1000, 1, row)
	}
	q := Query{From: 0, To: 4*3_600_000 - 1000, Tags: []int{0, 1, 2, 3, 4, 5, 6, 7}, MaxPoints: 600}
	b.ReportAllocs()
	for b.Loop() {
		w.Read(q)
	}
}

// TestBlocksAreNotSharedAfterAnOutage: memory freed by a long outage is reused once, so readings after it never
// overwrite each other.
func TestBlocksAreNotSharedAfterAnOutage(t *testing.T) {
	w := New(600)
	fill(w, 0, 300)
	const back = 100_000_000
	fill(w, back, 121)
	got := w.Read(Query{From: back, To: back + 120_000, Tags: []int{0}, MaxPoints: 200}).Tags[0].Min
	if len(got) != 121 || got[0] != 0 || got[60] != 60 || got[120] != 120 {
		t.Fatalf("%d points: %v", len(got), got)
	}
}
