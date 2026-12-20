package source

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
)

const fixture = "../../../../contracts/fixtures/sensor_frame/21.03/"

func copySplit(t *testing.T, split string) string {
	t.Helper()
	dst := filepath.Join(t.TempDir(), split)
	for _, rel := range []string{"manifest.json", "features/part-00000.parquet", "labels/part-00000.parquet"} {
		b, err := os.ReadFile(filepath.Join(fixture, split, rel))
		if err != nil {
			t.Fatal(err)
		}
		p := filepath.Join(dst, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, b, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return dst
}

func TestReplayReadsFixtureAndResumes(t *testing.T) {
	r, err := OpenReplay("p", fixture+"test1", "21.03", []string{"P1_FT01", "P1_LIT01"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	var ts []int64
	collect := func(_ context.Context, f frame.Frame) error {
		if len(f.Values) != 2 {
			t.Fatalf("frame has %d values", len(f.Values))
		}
		ts = append(ts, f.TS)
		return nil
	}
	if err := r.Run(context.Background(), -1<<62, collect); err != nil {
		t.Fatal(err)
	}
	if len(ts) != 600 {
		t.Fatalf("%d frames, want 600", len(ts))
	}
	all := ts
	ts = nil
	if err := r.Run(context.Background(), all[299], collect); err != nil {
		t.Fatal(err)
	}
	if len(ts) != 300 || ts[0] != all[300] {
		t.Fatalf("resume after the checkpoint gave %d frames from %d", len(ts), ts[0])
	}
}

func TestReplayRefusesBadSplits(t *testing.T) {
	cases := map[string]func(dir string){
		"tampered parquet": func(dir string) {
			p := filepath.Join(dir, "features/part-00000.parquet")
			b, _ := os.ReadFile(p)
			b[len(b)/2] ^= 0xff
			_ = os.WriteFile(p, b, 0o600)
		},
		"unlisted parquet": func(dir string) {
			_ = os.WriteFile(filepath.Join(dir, "features/part-00001.parquet"), []byte("x"), 0o600)
		},
		"no manifest": func(dir string) { _ = os.Remove(filepath.Join(dir, "manifest.json")) },
	}
	for name, breakIt := range cases {
		t.Run(name, func(t *testing.T) {
			dir := copySplit(t, "test1")
			breakIt(dir)
			if _, err := OpenReplay("p", dir, "21.03", []string{"P1_FT01"}, 0); !errors.Is(err, ErrManifest) {
				t.Fatalf("got %v, want ErrManifest", err)
			}
		})
	}
	if _, err := OpenReplay("p", fixture+"test1", "23.05", []string{"P1_FT01"}, 0); !errors.Is(err, ErrManifest) {
		t.Fatalf("wrong dataset version accepted: %v", err)
	}
	if _, err := OpenReplay("p", fixture+"test1", "21.03", []string{"NOT_A_TAG"}, 0); !errors.Is(err, ErrManifest) {
		t.Fatalf("missing tag accepted: %v", err)
	}
}

func TestReplayPacing(t *testing.T) {
	r, err := OpenReplay("p", fixture+"test1", "21.03", []string{"P1_FT01"}, 100)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Unix(0, 0)
	var slept time.Duration
	r.Now = func() time.Time { return now }
	r.Sleep = func(_ context.Context, d time.Duration) error {
		slept += max(d, 0)
		now = now.Add(max(d, 0))
		return nil
	}
	if err := r.Run(context.Background(), -1<<62, func(context.Context, frame.Frame) error { return nil }); err != nil {
		t.Fatal(err)
	}
	if want := 5990 * time.Millisecond; slept != want { // 599 s of data at 100x
		t.Fatalf("slept %s, want %s", slept, want)
	}
}

func TestSynthIsDeterministicAndResumes(t *testing.T) {
	b := Basis{NInput: 3, Idx: []int{0, 2}, Mean: []float64{1, 2}, Std: []float64{1, 1}, PMean: []float64{0, 0},
		Comps: [][]float64{{1, 0}}, Scale: []float64{1, 1}}
	s := NewSynth(Synth{Plant: "p", Basis: b, Start: 1000, Frames: 10, Seed: 3, AttackFrom: 2, AttackEvery: 5,
		AttackLen: 2, Offset: 10})
	var first, second []frame.Frame
	_ = s.Run(context.Background(), -1<<62, func(_ context.Context, f frame.Frame) error { first = append(first, f); return nil })
	_ = s.Run(context.Background(), 5000, func(_ context.Context, f frame.Frame) error { second = append(second, f); return nil })
	if len(first) != 10 || len(second) != 5 || second[0].TS != 6000 || second[0].Values[2] != first[5].Values[2] {
		t.Fatalf("resume: %d %d", len(first), len(second))
	}
	if !s.Attacking(2) || s.Attacking(4) || !s.Attacking(7) {
		t.Fatal("attack schedule")
	}
	// Tag 1 (unused by the model) stays 0; the attacked tag is the one off the PCA subspace (index 1 -> input 2).
	if first[2].Values[1] != 0 || first[2].Values[2]-first[1].Values[2] < 5 {
		t.Fatalf("attack not visible: %v %v", first[1].Values, first[2].Values)
	}
}
