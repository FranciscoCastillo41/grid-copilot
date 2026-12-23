package incident

import (
	"encoding/json"
	"math"
	"reflect"
	"slices"
	"testing"
)

var model = ModelRef{ArtifactSHA256: "a", ParamsSHA256: "p", K: 1, Anchor: 1}

const t0 = int64(1_600_000_000_000)

func run(t *testing.T, p Params, windows []Window, scores []float64) []Event {
	t.Helper()
	e, err := New("plant", p, model, windows)
	if err != nil {
		t.Fatal(err)
	}
	var out []Event
	for i, s := range scores {
		evs, _ := e.Step(Sample{TS: t0 + int64(i)*1000, Score: s})
		out = append(out, evs...)
	}
	return out
}

type brief struct {
	Kind     Kind
	At       int // second index of the event
	Start    int
	End      int
	Severity string
}

func briefs(evs []Event) []brief {
	out := make([]brief, 0, len(evs))
	for _, e := range evs {
		b := brief{Kind: e.Kind, At: int((e.TS - t0) / 1000), Start: int((e.StartTS - t0) / 1000), Severity: e.Severity}
		if e.Kind == Cleared {
			b.End = int((e.EndTS - t0) / 1000)
		}
		out = append(out, b)
	}
	return out
}

func TestEngineTable(t *testing.T) {
	nan := math.NaN()
	base := Params{Line: 1, OpenAfterS: 3, ClearRatio: 0.5, ClearAfterS: 2, HighRatio: 3}
	cases := []struct {
		name    string
		p       Params
		windows []Window
		scores  []float64
		want    []brief
	}{
		{
			name: "debounce: a 2 s blip never opens", p: base,
			scores: []float64{0, 2, 2, 0, 0},
			want:   []brief{},
		},
		{
			name: "debounce: opens on the 3rd second, start is the 1st", p: base,
			scores: []float64{0, 2, 2, 2, 2},
			want:   []brief{{Kind: Opened, At: 3, Start: 1, Severity: Low}},
		},
		{
			name: "hysteresis: dipping below the line but above 0.5 x line keeps it open", p: base,
			scores: []float64{2, 2, 2, 0.8, 0.8, 0.8, 2, 0.1, 0.1, 0},
			want: []brief{
				{Kind: Opened, At: 2, Start: 0, Severity: Low},
				{Kind: Cleared, At: 8, Start: 0, End: 6, Severity: Low},
			},
		},
		{
			name: "grouping: a 1 s quiet gap does not split the incident", p: base,
			scores: []float64{2, 2, 2, 0, 2, 0, 0},
			want: []brief{
				{Kind: Opened, At: 2, Start: 0, Severity: Low},
				{Kind: Cleared, At: 6, Start: 0, End: 4, Severity: Low},
			},
		},
		{
			name: "escalation once when the peak crosses high_ratio", p: base,
			scores: []float64{2, 2, 2, 4, 5, 0, 0},
			want: []brief{
				{Kind: Opened, At: 2, Start: 0, Severity: Low},
				{Kind: Escalated, At: 3, Start: 0, Severity: High},
				{Kind: Cleared, At: 6, Start: 0, End: 4, Severity: High},
			},
		},
		{
			name: "opens high when the debounce run already peaked", p: base,
			scores: []float64{5, 2, 2},
			want:   []brief{{Kind: Opened, At: 2, Start: 0, Severity: High}},
		},
		{
			name: "NaN never alarms and counts as quiet", p: base,
			scores: []float64{2, nan, 2, 2, 2, nan, nan},
			want: []brief{
				{Kind: Opened, At: 4, Start: 2, Severity: Low},
				{Kind: Cleared, At: 6, Start: 2, End: 4, Severity: Low},
			},
		},
		{
			name: "maintenance window holds the incident back, it opens after the window", p: base,
			windows: []Window{{Start: t0, End: t0 + 4000, Reason: "pump swap"}},
			scores:  []float64{2, 2, 2, 2, 2, 2, 2},
			want:    []brief{{Kind: Opened, At: 6, Start: 4, Severity: Low}},
		},
		{
			name:   "merge gap: a new alarm soon after a clear re-opens the same incident",
			p:      Params{Line: 1, OpenAfterS: 2, ClearRatio: 1, ClearAfterS: 1, HighRatio: 3, MergeGapS: 3},
			scores: []float64{1.5, 1.5, 0, 0, 1.5, 1.5, 0, 0, 0, 0, 0, 1.5, 1.5},
			want: []brief{
				{Kind: Opened, At: 1, Start: 0, Severity: Low},
				{Kind: Cleared, At: 2, Start: 0, End: 1, Severity: Low},
				{Kind: Reopened, At: 5, Start: 0, Severity: Low},
				{Kind: Cleared, At: 6, Start: 0, End: 5, Severity: Low},
				{Kind: Opened, At: 12, Start: 11, Severity: Low},
			},
		},
		{
			name:   "NaN holds an open incident when HoldOnNaN (a sensor dropout is not a clear)",
			p:      Params{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 2, HighRatio: 3, HoldOnNaN: true},
			scores: []float64{1.5, nan, nan, nan, nan, 1.5, 0, 0},
			want: []brief{
				{Kind: Opened, At: 0, Start: 0, Severity: Low},
				{Kind: Cleared, At: 7, Start: 0, End: 5, Severity: Low},
			},
		},
		{
			name:   "NaN does not restart the debounce when HoldOnNaN (one lost second in three must not hide an attack)",
			p:      Params{Line: 1, OpenAfterS: 3, ClearRatio: 1, ClearAfterS: 9, HighRatio: 3, HoldOnNaN: true},
			scores: []float64{1.5, 1.5, nan, 1.5},
			want:   []brief{{Kind: Opened, At: 3, Start: 0, Severity: Low}},
		},
		{
			name:   "a dropout longer than the debounce restarts it, or the incident would be dated from before it",
			p:      Params{Line: 1, OpenAfterS: 2, ClearRatio: 1, ClearAfterS: 9, HighRatio: 3, HoldOnNaN: true},
			scores: []float64{1.5, nan, nan, nan, nan, 1.5, 0},
			want:   []brief{},
		},
		{
			name:    "a maintenance window restarts the debounce even without a score",
			p:       Params{Line: 1, OpenAfterS: 3, ClearRatio: 1, ClearAfterS: 9, HighRatio: 3, HoldOnNaN: true},
			windows: []Window{{Start: t0 + 2000, End: t0 + 3000}},
			scores:  []float64{1.5, 1.5, nan, 1.5, 1.5},
			want:    []brief{},
		},
		{
			name: "seconds before a maintenance window do not count after it", p: base,
			windows: []Window{{Start: t0 + 2000, End: t0 + 3000}},
			scores:  []float64{2, 2, 2, 2, 2},
			want:    []brief{},
		},
		{
			name:   "a peak exactly at high_ratio is high",
			p:      Params{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 2},
			scores: []float64{1.5, 2},
			want: []brief{
				{Kind: Opened, At: 0, Start: 0, Severity: Low},
				{Kind: Escalated, At: 1, Start: 0, Severity: High},
			},
		},
		{
			name: "parity: a score exactly on the line is not above it", p: Parity(1),
			scores: []float64{1, 1.5},
			want:   []brief{{Kind: Opened, At: 1, Start: 1, Severity: Low}},
		},
		{
			name: "parity: every run above the line is one incident", p: Parity(1),
			scores: []float64{0, 1.5, 0, 1.5, 1.5, 1, 1.5},
			want: []brief{
				{Kind: Opened, At: 1, Start: 1, Severity: Low},
				{Kind: Cleared, At: 2, Start: 1, End: 1, Severity: Low},
				{Kind: Opened, At: 3, Start: 3, Severity: Low},
				{Kind: Cleared, At: 5, Start: 3, End: 4, Severity: Low},
				{Kind: Opened, At: 6, Start: 6, Severity: Low},
			},
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := briefs(run(t, c.p, c.windows, c.scores))
			if !reflect.DeepEqual(got, c.want) {
				t.Fatalf("got  %+v\nwant %+v", got, c.want)
			}
		})
	}
}

func TestGapClosesIncident(t *testing.T) {
	e, err := New("plant", Parity(1), model, nil)
	if err != nil {
		t.Fatal(err)
	}
	e.Step(Sample{TS: t0, Score: 1.5})
	e.Step(Sample{TS: t0 + 1000, Score: 1.5})
	evs, _ := e.Step(Sample{TS: t0 + 5000, Score: 1.5}) // 3 s missing
	got := briefs(evs)
	want := []brief{
		{Kind: Cleared, At: 1, Start: 0, End: 1, Severity: Low},
		{Kind: Opened, At: 5, Start: 5, Severity: Low},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v want %+v", got, want)
	}
	if evs[0].Reason != ReasonStreamGap || evs[0].IncidentID == evs[1].IncidentID {
		t.Fatalf("gap clear: %+v", evs[0])
	}
}

// TestGapRestartsEverything: one missing second is a gap, and nothing from before it counts after it: not the
// debounce, not the evidence.
func TestGapRestartsEverything(t *testing.T) {
	steps := func(p Params, at map[int64]float64) []Event {
		e, err := New("plant", p, model, nil)
		if err != nil {
			t.Fatal(err)
		}
		var out []Event
		for s := range int64(12) {
			if v, ok := at[s]; ok {
				evs, _ := e.Step(Sample{TS: t0 + s*1000, Score: v})
				out = append(out, evs...)
			}
		}
		return out
	}
	evs := steps(Parity(1), map[int64]float64{0: 1.5, 2: 1.5})
	if len(evs) != 3 || evs[1].Kind != Cleared || evs[1].Reason != ReasonStreamGap || evs[2].Kind != Opened {
		t.Errorf("one missing second: %+v", briefs(evs))
	}
	debounce := Params{Line: 1, OpenAfterS: 3, ClearRatio: 1, ClearAfterS: 1, HighRatio: 3}
	if evs := steps(debounce, map[int64]float64{0: 2, 1: 2, 10: 2, 11: 2}); len(evs) != 0 {
		t.Errorf("debounce counted across a gap: %+v", briefs(evs))
	}
	evidence := Params{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 9, EvidenceS: 4}
	evs = steps(evidence, map[int64]float64{0: 0.1, 1: 0.2, 10: 2})
	if len(evs) != 1 || evs[0].Evidence.FromTS != t0+10_000 || len(evs[0].Evidence.Scores) != 1 {
		t.Errorf("evidence from before the gap: %+v", evs)
	}
}

// TestEvidenceStartsWhereItsScoresDo: once older scores fall out, the start time moves with them.
func TestEvidenceStartsWhereItsScoresDo(t *testing.T) {
	p := Params{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 9, EvidenceS: 2}
	evs := run(t, p, nil, []float64{0, 0, 0, 0, 0, 2})
	if len(evs) != 1 || evs[0].Evidence.FromTS != t0+4000 || len(evs[0].Evidence.Scores) != 2 {
		t.Fatalf("%+v", evs)
	}
}

// TestReopenedKeepsItsWorst: an incident that was high comes back high, with its peak, even if it returns weaker.
func TestReopenedKeepsItsWorst(t *testing.T) {
	p := Params{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 3, MergeGapS: 5}
	evs := run(t, p, nil, []float64{5, 0, 1.5})
	if len(evs) != 3 || evs[2].Kind != Reopened || evs[2].Severity != High || evs[2].Peak != 5 {
		t.Fatalf("%+v", evs)
	}
}

func TestGapWithinMergeGapReopens(t *testing.T) {
	p := Params{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 5, HighRatio: 3, MergeGapS: 30}
	e, _ := New("plant", p, model, nil)
	e.Step(Sample{TS: t0, Score: 1.5})
	evs, _ := e.Step(Sample{TS: t0 + 3000, Score: 1.5}) // one shed/missing frame pair
	if len(evs) != 2 || evs[0].Kind != Cleared || evs[1].Kind != Reopened || evs[0].IncidentID != evs[1].IncidentID {
		t.Fatalf("gap inside merge window: %+v", briefs(evs))
	}
}

func TestRetire(t *testing.T) {
	e, _ := New("plant", Parity(1), model, nil)
	e.Step(Sample{TS: t0, Score: 1.5})
	evs := e.Retire()
	if len(evs) != 1 || evs[0].Reason != ReasonModelChanged || evs[0].TS != t0 {
		t.Fatalf("retire: %+v", evs)
	}
	if evs := e.Retire(); len(evs) != 0 {
		t.Fatalf("second retire: %+v", evs)
	}
}

func TestDuplicateFramesIgnored(t *testing.T) {
	e, _ := New("plant", Parity(1), model, nil)
	e.Step(Sample{TS: t0, Score: 2})
	if evs, _ := e.Step(Sample{TS: t0, Score: 0}); evs != nil {
		t.Fatalf("duplicate frame produced %v", evs)
	}
}

func TestParamsValidate(t *testing.T) {
	bad := []Params{
		{Line: 0, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 1},
		{Line: 1, OpenAfterS: 0, ClearRatio: 1, ClearAfterS: 1, HighRatio: 1},
		{Line: 1, OpenAfterS: 1, ClearRatio: 1.5, ClearAfterS: 1, HighRatio: 1},
		{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 0, HighRatio: 1},
		{Line: 1, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 0.5},
	}
	for _, p := range bad {
		if p.Validate() == nil {
			t.Errorf("accepted %+v", p)
		}
	}
	if _, err := New("p", Parity(1), model, []Window{{Start: 5, End: 5}}); err == nil {
		t.Error("accepted an empty maintenance window")
	}
}

// decode turns fuzz bytes into seconds: each byte is a score (0..2.55 in steps of 0.01, 255 = NaN); a byte
// with value 254 instead inserts a 3 s gap before the next second.
func decode(data []byte) []Sample {
	var out []Sample
	ts := t0
	for _, b := range data {
		switch b {
		case 254:
			ts += 3000
			continue
		case 255:
			out = append(out, Sample{TS: ts, Score: math.NaN()})
		default:
			out = append(out, Sample{TS: ts, Score: float64(b) / 100})
		}
		ts += 1000
	}
	return out
}

type span struct{ start, end int64 }

// oracle: Phase 3's definition, maximal runs of score > line inside each contiguous track.
func oracle(samples []Sample, line float64) (closed []span, open *span) {
	var cur *span
	var last int64
	for i, s := range samples {
		if i > 0 && s.TS-last != 1000 && cur != nil {
			closed = append(closed, *cur)
			cur = nil
		}
		if !math.IsNaN(s.Score) && s.Score > line {
			if cur == nil {
				cur = &span{start: s.TS}
			}
			cur.end = s.TS
		} else if cur != nil {
			closed = append(closed, *cur)
			cur = nil
		}
		last = s.TS
	}
	return closed, cur
}

func FuzzParityMatchesRuns(f *testing.F) {
	f.Add([]byte{0, 150, 150, 0, 254, 150, 255, 150})
	f.Add([]byte{101, 99, 100, 101})
	f.Add([]byte{100, 150}) // exactly on the line, then above it
	f.Fuzz(func(t *testing.T, data []byte) {
		samples := decode(data)
		e, err := New("plant", Parity(1), model, nil)
		if err != nil {
			t.Fatal(err)
		}
		var closed []span
		var opened []int64
		for _, s := range samples {
			evs, _ := e.Step(s)
			for _, ev := range evs {
				switch ev.Kind {
				case Opened:
					opened = append(opened, ev.StartTS)
				case Cleared:
					closed = append(closed, span{ev.StartTS, ev.EndTS})
				}
			}
		}
		wantClosed, wantOpen := oracle(samples, 1)
		if !reflect.DeepEqual(closed, wantClosed) && len(closed)+len(wantClosed) > 0 {
			t.Fatalf("closed %v want %v", closed, wantClosed)
		}
		var wantOpened []int64
		for _, s := range wantClosed {
			wantOpened = append(wantOpened, s.start)
		}
		if wantOpen != nil {
			wantOpened = append(wantOpened, wantOpen.start)
		}
		if !slices.Equal(opened, wantOpened) {
			t.Fatalf("opened at %v, want %v", opened, wantOpened)
		}
	})
}

// FuzzInvariants checks, for arbitrary params and scores: ids are unique per incident, every incident opens
// before it escalates or clears, clears at most once, never overlaps another, and a checkpoint restored at
// any second (through JSON, as the store does) continues exactly as the uninterrupted engine.
func FuzzInvariants(f *testing.F) {
	f.Add([]byte{150, 150, 150, 40, 90, 250, 0, 0, 0, 254, 150}, uint8(2), uint8(50), uint8(2), uint8(5), uint8(3))
	f.Fuzz(func(t *testing.T, data []byte, openAfter, clearPct, clearAfter, cut, merge uint8) {
		p := Params{
			Line: 1, OpenAfterS: int(openAfter%5) + 1, ClearRatio: float64(clearPct%100+1) / 100,
			ClearAfterS: int(clearAfter%5) + 1, HighRatio: 2, EvidenceS: 4, MergeGapS: int(merge % 8),
			HoldOnNaN: merge&8 != 0,
		}
		samples := decode(data)
		full, _ := New("plant", p, model, nil)
		var all []Event
		for _, s := range samples {
			evs, _ := full.Step(s)
			all = append(all, evs...)
		}
		checkInvariants(t, all)

		// Same stream, interrupted at `cut` and resumed from a JSON round-tripped checkpoint.
		k := 0
		if len(samples) > 0 {
			k = int(cut) % (len(samples) + 1)
		}
		a, _ := New("plant", p, model, nil)
		var resumed []Event
		for _, s := range samples[:k] {
			evs, _ := a.Step(s)
			resumed = append(resumed, evs...)
		}
		blob, err := json.Marshal(a.State())
		if err != nil {
			t.Fatal(err)
		}
		var st State
		if err := json.Unmarshal(blob, &st); err != nil {
			t.Fatal(err)
		}
		b, _ := New("plant", p, model, nil)
		b.Restore(st)
		for _, s := range samples { // replays from the start: frames at or before the checkpoint are ignored
			evs, _ := b.Step(s)
			resumed = append(resumed, evs...)
		}
		if !sameEvents(all, resumed) {
			t.Fatalf("resume at %d differs:\n%+v\n%+v", k, briefs(all), briefs(resumed))
		}
	})
}

func sameEvents(a, b []Event) bool {
	ja, _ := json.Marshal(a)
	jb, _ := json.Marshal(b)
	return string(ja) == string(jb)
}

func checkInvariants(t *testing.T, evs []Event) {
	t.Helper()
	state := map[string]Kind{}
	var openID string
	var lastEnd int64 = math.MinInt64
	for _, e := range evs {
		prev, seen := state[e.IncidentID]
		switch e.Kind {
		case Opened, Reopened:
			if e.Kind == Opened && seen {
				t.Fatalf("incident %s opened twice", e.IncidentID)
			}
			if e.Kind == Reopened && prev != Cleared {
				t.Fatalf("incident %s reopened from state %q", e.IncidentID, prev)
			}
			if openID != "" {
				t.Fatalf("incident %s opened while %s is open", e.IncidentID, openID)
			}
			if (e.Kind == Opened && e.StartTS <= lastEnd) || e.StartTS > e.TS {
				t.Fatalf("incident %s start %d overlaps the previous end %d or is after %d", e.IncidentID, e.StartTS,
					lastEnd, e.TS)
			}
			openID = e.IncidentID
		case Escalated:
			if !seen || prev == Cleared || e.IncidentID != openID {
				t.Fatalf("escalated %s in state %q", e.IncidentID, prev)
			}
		case Cleared:
			if !seen || prev == Cleared || e.IncidentID != openID {
				t.Fatalf("cleared %s in state %q", e.IncidentID, prev)
			}
			if e.EndTS < e.StartTS || e.EndTS > e.TS {
				t.Fatalf("cleared %s with end %d outside [%d, %d]", e.IncidentID, e.EndTS, e.StartTS, e.TS)
			}
			lastEnd, openID = e.EndTS, ""
		case Acknowledged:
			t.Fatalf("engine wrote an acknowledgement")
		}
		state[e.IncidentID] = e.Kind
	}
}
