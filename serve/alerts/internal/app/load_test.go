package app

import (
	"context"
	"math"
	"os"
	"runtime"
	"slices"
	"strconv"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// TestLoad runs N synthetic plants through the whole service at `speed` x real time and reports the
// sensor-to-visible latency of every incident event: from the frame entering the service to its event being
// committed to the store and handed to stream clients. Run with
//
//	ALERTS_LOAD_SECONDS=30 ALERTS_LOAD_PLANTS=100 ALERTS_LOAD_SPEED=10 go test -run TestLoad -v ./internal/app
//
// Budget (docs/standards/04-serving.md): end-to-end sample to alert visible in the API <= 2 s p99.
func TestLoad(t *testing.T) {
	secs := envInt(t, "ALERTS_LOAD_SECONDS", 0)
	if secs == 0 {
		t.Skip("set ALERTS_LOAD_SECONDS to run the load test")
	}
	plants := envInt(t, "ALERTS_LOAD_PLANTS", 100)
	speed := float64(envInt(t, "ALERTS_LOAD_SPEED", 10))
	frames := int(float64(secs) * speed)
	c := testConfig(t, plants, frames, speed)
	c.HistoryS = envInt(t, "ALERTS_LOAD_HISTORY_S", c.HistoryS)

	var latencies []float64
	byKind := map[incident.Kind]int{}
	start := time.Now()
	err := Run(context.Background(), c, quiet(), func(s *Service) {
		s.Hub.Observe(func(evs []store.Stored) { // runs on the store writer, right after the commit
			for _, e := range evs {
				if !e.Event.Ingested.IsZero() {
					latencies = append(latencies, time.Since(e.Event.Ingested).Seconds())
				}
				byKind[e.Event.Kind]++
			}
		})
	})
	if err != nil {
		t.Fatal(err)
	}
	wall := time.Since(start)
	if len(latencies) == 0 {
		t.Fatal("no incident events")
	}
	slices.Sort(latencies)
	q := func(p float64) float64 {
		return latencies[int(math.Ceil(p*float64(len(latencies))))-1] * 1000
	}
	var ms runtime.MemStats
	runtime.ReadMemStats(&ms)
	t.Logf("plants=%d speed=%.0fx frames=%d (%.0f frames/s offered) wall=%s events=%d %v", plants, speed,
		plants*frames, float64(plants)*speed, wall.Round(time.Millisecond), len(latencies), byKind)
	t.Logf("sensor->visible ms: p50=%.2f p90=%.2f p99=%.2f max=%.2f; heap in use %.1f MB; %d CPUs", q(0.5), q(0.9),
		q(0.99), latencies[len(latencies)-1]*1000, float64(ms.HeapInuse)/1e6, runtime.NumCPU())
	if q(0.99) > 2000 {
		t.Fatalf("p99 %.0f ms is over the 2 s budget", q(0.99))
	}
}

func envInt(t *testing.T, key string, def int) int {
	t.Helper()
	v := os.Getenv(key)
	if v == "" {
		return def
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		t.Fatalf("%s=%q: %v", key, v, err)
	}
	return n
}
