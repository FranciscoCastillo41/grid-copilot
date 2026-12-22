// Package history keeps the last few hours of one plant's readings and scores in memory, so a client can draw
// what a tag did around an alarm (ADR 0024). It is a view for people: scores and incidents never read it.
package history

import (
	"math"
	"slices"
	"sort"
	"sync"
)

// chunkRows is how many seconds one block holds. Whole blocks are dropped and reused as the window moves on, so
// growing never copies old readings and a plant that has run for a minute does not hold hours of memory.
const chunkRows = 60

// Window is one plant's recent readings. One goroutine appends; any number may query.
type Window struct {
	mu       sync.RWMutex
	windowMS int64
	width    int      // columns per row: the score, then every tag in frame order
	chunks   []*chunk // oldest first
	spare    *chunk   // the last block dropped, for the next append that needs one
}

type chunk struct {
	ts   []int64
	rows []float32 // len(ts) * width
}

// New makes a window that keeps windowS seconds of readings; 0 keeps nothing.
func New(windowS int) *Window { return &Window{windowMS: int64(windowS) * 1000} }

// Append adds one second. Frames must arrive in time order, as the pipeline scores them; values is copied. NaN
// means missing. Readings are kept as float32 (7 significant digits, more than the instruments give).
func (w *Window) Append(ts int64, score float64, values []float64) {
	if w.windowMS == 0 {
		return
	}
	w.mu.Lock()
	defer w.mu.Unlock()
	w.width = len(values) + 1
	c := w.tail(ts)
	c.ts = append(c.ts, ts)
	c.rows = append(c.rows, float32(score))
	for _, v := range values {
		c.rows = append(c.rows, float32(v))
	}
}

// tail returns the block to append to, first dropping blocks that have left the window entirely.
func (w *Window) tail(ts int64) *chunk {
	gone := 0
	for gone < len(w.chunks) && w.chunks[gone].ts[len(w.chunks[gone].ts)-1] <= ts-w.windowMS {
		gone++
	}
	if gone > 0 {
		w.spare = w.chunks[gone-1]
		w.chunks = slices.Delete(w.chunks, 0, gone)
	}
	if n := len(w.chunks); n > 0 && len(w.chunks[n-1].ts) < chunkRows {
		return w.chunks[n-1]
	}
	c := w.spare
	if w.spare = nil; c == nil {
		c = &chunk{ts: make([]int64, 0, chunkRows), rows: make([]float32, 0, chunkRows*w.width)}
	}
	c.ts, c.rows = c.ts[:0], c.rows[:0]
	w.chunks = append(w.chunks, c)
	return c
}

// Query asks for a time range (both ends included) in at most MaxPoints steps (2 or more).
type Query struct {
	From, To  int64 // UTC epoch milliseconds
	Tags      []int // tag positions in the frame
	MaxPoints int
}

// Extremes is one line's lowest and highest reading in each step. NaN: no reading in that step.
type Extremes struct {
	Min, Max []float32
}

// Result is a range of readings on an even time grid: point i covers StartTS + i*StepS seconds. It has no points
// when nothing is held in the range.
type Result struct {
	Oldest, Newest int64 // the span held; both 0 when nothing is
	StartTS        int64
	StepS          int64
	Score          Extremes
	Tags           []Extremes // in Query.Tags order
}

// Newest returns the newest second held, 0 when there is none.
func (w *Window) Newest() int64 {
	w.mu.RLock()
	defer w.mu.RUnlock()
	_, newest := w.span()
	return newest
}

func (w *Window) span() (oldest, newest int64) {
	if len(w.chunks) == 0 {
		return 0, 0
	}
	last := w.chunks[len(w.chunks)-1].ts
	return w.chunks[0].ts[0], last[len(last)-1]
}

// Read reduces the part of a range that is held to at most q.MaxPoints steps, keeping each step's lowest and
// highest reading so a one-second spike is never averaged away. Steps start on whole multiples of their length,
// and the length depends only on how long the range is, so a live chart that asks again a second later gets the
// same steps, not slightly shifted ones.
func (w *Window) Read(q Query) Result {
	w.mu.RLock()
	defer w.mu.RUnlock()
	oldest, newest := w.span()
	res := Result{Oldest: oldest, Newest: newest, StepS: 1, Tags: make([]Extremes, len(q.Tags))}
	from, to := max(q.From, oldest), min(q.To, newest)
	if len(w.chunks) == 0 || from > to {
		return res
	}
	stepMS, start, n := grid(from, to, int64(q.MaxPoints))
	res.StartTS, res.StepS, res.Score = start, stepMS/1000, empty(n)
	for i := range res.Tags {
		res.Tags[i] = empty(n)
	}
	for _, c := range w.chunks {
		lo := sort.Search(len(c.ts), func(i int) bool { return c.ts[i] >= start })
		for i := lo; i < len(c.ts) && c.ts[i] <= to; i++ {
			at := (c.ts[i] - start) / stepMS
			row := c.rows[i*w.width : (i+1)*w.width]
			res.Score.add(at, row[0])
			for k, tag := range q.Tags {
				res.Tags[k].add(at, row[tag+1])
			}
		}
	}
	return res
}

// grid cuts from..to into at most maxPoints whole-second steps. Wherever a range of n seconds starts, steps of s
// seconds touch at most ceil((n-1)/s) + 1 of them, so s = ceil((n-1)/(maxPoints-1)) always fits.
func grid(from, to, maxPoints int64) (stepMS, start, points int64) {
	first, last := from/1000, to/1000
	step := int64(1)
	if span := last - first; span >= maxPoints {
		step = (span + maxPoints - 2) / (maxPoints - 1)
	}
	start = first - first%step
	return step * 1000, start * 1000, (last-start)/step + 1
}

func empty(n int64) Extremes {
	e := Extremes{Min: make([]float32, n), Max: make([]float32, n)}
	nan := float32(math.NaN())
	for i := range e.Min {
		e.Min[i], e.Max[i] = nan, nan
	}
	return e
}

func (e *Extremes) add(at int64, v float32) {
	if v != v { // NaN: a missing reading leaves the step as it is
		return
	}
	if !(e.Min[at] <= v) { // also true while the step is still NaN
		e.Min[at] = v
	}
	if !(e.Max[at] >= v) {
		e.Max[at] = v
	}
}
