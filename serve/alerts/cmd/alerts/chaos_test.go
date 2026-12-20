package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

const golden = "../../../../contracts/fixtures/pca_scorer/21.03/"

type receiver struct {
	mu   sync.Mutex
	keys map[string]int
}

func (r *receiver) ServeHTTP(w http.ResponseWriter, req *http.Request) {
	r.mu.Lock()
	r.keys[req.Header.Get("Idempotency-Key")]++
	r.mu.Unlock()
	w.WriteHeader(http.StatusOK)
}

func (r *receiver) snapshot() (unique, total int) {
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, n := range r.keys {
		unique++
		total += n
	}
	return unique, total
}

func writeConfig(t *testing.T, dir, db, hook string, speed float64) string {
	t.Helper()
	pin := func(p string) map[string]string {
		b, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		s := sha256.Sum256(b)
		abs, _ := filepath.Abs(p)
		return map[string]string{"path": abs, "sha256": hex.EncodeToString(s[:])}
	}
	var plants []map[string]any
	for i := range 3 {
		plants = append(plants, map[string]any{"id": "plant-" + string(rune('a'+i)), "source": map[string]any{
			"kind": "synth", "speed": speed, "frames": 3000, "seed": i + 1, "start_ts_ms": 1_600_000_000_000,
			"attack_from": 30 + 7*i, "attack_every": 120, "attack_len": 20, "offset": 12, "noise": 0.3,
		}})
	}
	cfg := map[string]any{
		"dataset_version": "21.03", "artifact": pin(golden + "pca_scorer.json"),
		"frozen": pin(golden + "frozen_params.json"), "store_path": db, "http_addr": "127.0.0.1:0",
		"engine":           map[string]any{"open_after_s": 3, "clear_ratio": 0.8, "clear_after_s": 10, "high_ratio": 2, "evidence_s": 20, "top_tags": 3},
		"checkpoint_every": 25, "exit_when_done": true, "plants": plants, "log_level": "warn",
		"retry_base": "20ms", "retry_max": "200ms",
		"routes": []map[string]any{{"name": "pager", "url": hook, "severities": []string{"low", "high"},
			"kinds": []string{"opened", "escalated", "cleared"}, "timeout": "2s", "max_attempts": 20}},
	}
	b, _ := json.Marshal(cfg)
	path := filepath.Join(dir, filepath.Base(db)+".json")
	if err := os.WriteFile(path, b, 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

// TestChaosKillMidStream SIGKILLs the real binary at random moments until its replay completes, and requires
// the final log to equal an uninterrupted run's: no lost and no duplicate incident events, every delivery made,
// and the pager receiving every idempotency key (repeats of a key are allowed: at-least-once to the receiver,
// which dedupes on the key).
func TestChaosKillMidStream(t *testing.T) {
	if testing.Short() {
		t.Skip("builds and kills the binary repeatedly")
	}
	dir := t.TempDir()
	bin := filepath.Join(dir, "alerts")
	build := exec.Command("go", "build", "-o", bin, ".")
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("build: %v\n%s", err, out)
	}
	run := func(cfg string) *exec.Cmd {
		cmd := exec.Command(bin, "serve", "-config", cfg) //nolint:gosec // test binary
		cmd.Stderr = os.Stderr
		if err := cmd.Start(); err != nil {
			t.Fatal(err)
		}
		return cmd
	}

	refHook := &receiver{keys: map[string]int{}}
	refSrv := httptest.NewServer(refHook)
	defer refSrv.Close()
	refDB := filepath.Join(dir, "ref.db")
	if err := run(writeConfig(t, dir, refDB, refSrv.URL, 0)).Wait(); err != nil {
		t.Fatalf("reference run: %v", err)
	}

	hook := &receiver{keys: map[string]int{}}
	srv := httptest.NewServer(hook)
	defer srv.Close()
	db := filepath.Join(dir, "chaos.db")
	cfg := writeConfig(t, dir, db, srv.URL, 1000) // ~3 s per run, so kills land mid-stream
	rng := rand.New(rand.NewPCG(42, 7))           //nolint:gosec // test
	kills := 0
	for attempt := 0; ; attempt++ {
		if attempt > 60 {
			t.Fatal("replay never completed")
		}
		cmd := run(cfg)
		exited := make(chan error, 1)
		go func() { exited <- cmd.Wait() }()
		select {
		case err := <-exited:
			if err != nil {
				t.Fatalf("run %d failed: %v", attempt, err)
			}
		case <-time.After(time.Duration(80+rng.IntN(400)) * time.Millisecond):
			_ = cmd.Process.Signal(syscall.SIGKILL)
			err := <-exited
			var ee *exec.ExitError
			if errors.As(err, &ee) && ee.Sys().(syscall.WaitStatus).Signaled() {
				kills++
				continue
			}
			if err != nil {
				t.Fatalf("run %d: %v", attempt, err)
			}
		}
		break
	}
	if kills < 5 {
		t.Fatalf("only %d kills landed; the test did not exercise recovery", kills)
	}
	want, got := events(t, refDB), events(t, db)
	if !slices.Equal(want, got) {
		t.Fatalf("after %d kills the log differs: %d events vs %d uninterrupted", kills, len(got), len(want))
	}
	counts := outbox(t, db)
	unique, total := hook.snapshot()
	t.Logf("kills=%d events=%d deliveries=%v pager: %d keys, %d requests (%d resent after a kill)", kills,
		len(got), counts, unique, total, total-unique)
	if counts["pending"] != 0 || counts["failed"] != 0 || unique != counts["delivered"] {
		t.Fatalf("deliveries %v, pager saw %d unique keys", counts, unique)
	}
	if refUnique, _ := refHook.snapshot(); refUnique != unique {
		t.Fatalf("pager saw %d keys, uninterrupted run %d", unique, refUnique)
	}
}

func events(t *testing.T, db string) []string {
	t.Helper()
	st, err := store.Open(context.Background(), db, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	evs, err := st.EventsSince(context.Background(), 0, 1_000_000)
	if err != nil {
		t.Fatal(err)
	}
	out := make([]string, 0, len(evs))
	for _, e := range evs {
		b, _ := json.Marshal(e.Event)
		out = append(out, string(b))
	}
	slices.Sort(out)
	return out
}

func outbox(t *testing.T, db string) map[string]int {
	t.Helper()
	st, err := store.Open(context.Background(), db, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	c, err := st.OutboxCounts(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	return c
}
