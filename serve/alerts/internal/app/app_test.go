package app

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/api"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/config"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

const golden = "../../../../contracts/fixtures/pca_scorer/21.03/"

func pin(t testing.TB, path string) config.Pinned {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	s := sha256.Sum256(b)
	return config.Pinned{Path: path, SHA256: hex.EncodeToString(s[:])}
}

// testConfig is a config with synthetic plants that attack every `every` seconds.
func testConfig(t testing.TB, plants, frames int, speed float64) *config.Config {
	t.Helper()
	c := &config.Config{
		DatasetVersion: "21.03", Artifact: pin(t, golden+"pca_scorer.json"), Frozen: pin(t, golden+"frozen_params.json"),
		StorePath: filepath.Join(t.TempDir(), "alerts.db"), HTTPAddr: "127.0.0.1:0", QueueFrames: 256,
		Overflow: "block", CheckpointEvery: 30, WriteBatch: 64, HistoryS: 4 * 3600, ExitWhenDone: true,
		RetryBase: config.Duration(10 * time.Millisecond), RetryMax: config.Duration(100 * time.Millisecond),
		Engine: config.Engine{OpenAfterS: 3, ClearRatio: 0.8, ClearAfterS: 10, HighRatio: 2, EvidenceS: 30, TopTags: 3},
	}
	for i := range plants {
		c.Plants = append(c.Plants, config.Plant{ID: fmt.Sprintf("plant-%03d", i), Source: config.Source{
			Kind: "synth", Speed: speed, Frames: frames, Seed: uint64(i + 1), StartMS: 1_600_000_000_000,
			AttackFrom: 20 + i%10, AttackEvery: 60, AttackLen: 15, Offset: 12, Noise: 0.3,
		}})
	}
	return c
}

func quiet() *slog.Logger { return slog.New(slog.NewTextHandler(io.Discard, nil)) }

// TestServiceEndToEnd runs the real service in-process: synthetic plants, the API, acknowledgement and the
// SSE stream resumed with Last-Event-ID.
func TestServiceEndToEnd(t *testing.T) {
	c := testConfig(t, 2, 200, 0)
	c.ExitWhenDone = false
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	svcCh := make(chan *Service, 1)
	done := make(chan error, 1)
	go func() { done <- Run(ctx, c, quiet(), func(s *Service) { svcCh <- s }) }()
	svc := <-svcCh
	base := "http://" + svc.Addr.String()

	select { // both plants' 200 s written
	case <-svc.Pipeline.Done():
	case <-time.After(20 * time.Second):
		t.Fatal("pipeline never finished")
	}
	var list struct{ Incidents []store.Incident }
	getJSON(t, base+"/incidents?status=cleared", &list)
	if len(list.Incidents) < 4 { // 3 attacks per plant in 200 s
		t.Fatalf("%d cleared incidents, want >= 4", len(list.Incidents))
	}
	inc := list.Incidents[0]
	if inc.Model.ParamsSHA256 != svc.Champion.Ref.ParamsSHA256 || inc.Line != svc.Champion.Line || inc.Evidence == nil {
		t.Fatalf("incident lacks provenance or evidence: %+v", inc)
	}

	ack := func(body string) int {
		resp, err := http.Post(base+"/incidents/"+inc.ID+"/ack", "application/json", strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		_ = resp.Body.Close()
		return resp.StatusCode
	}
	if code := ack(`{"operator":"dana","verdict":"real"}`); code != http.StatusCreated {
		t.Fatalf("ack: %d", code)
	}
	if code := ack(`{"operator":"dana","verdict":"real"}`); code != http.StatusOK {
		t.Fatalf("repeat ack: %d", code)
	}
	for _, bad := range []string{`{}`, `{"operator":"x","verdict":"maybe"}`, `{"operator":"x","extra":1}`} {
		if code := ack(bad); code != http.StatusBadRequest {
			t.Fatalf("ack %s: %d", bad, code)
		}
	}
	if resp, err := http.Get(base + "/incidents/nope"); err != nil || resp.StatusCode != http.StatusNotFound {
		t.Fatalf("unknown incident: %v %v", resp, err)
	}
	var got store.Incident
	getJSON(t, base+"/incidents/"+inc.ID, &got)
	if !got.Acked || got.Verdict != "real" || len(got.Events) < 3 {
		t.Fatalf("after ack: %+v", got)
	}

	// The history a chart draws is what the alarm was raised on: each top tag's reading at the opening second.
	opened := got.Events[0].Event
	for _, tag := range opened.Evidence.TopTags {
		var h api.HistoryView
		getJSON(t, fmt.Sprintf("%s/plants/%s/history?tags=%s&from_ts_ms=%d&to_ts_ms=%[4]d", base, inc.Plant, tag.Tag,
			opened.TS), &h)
		if len(h.Tags) != 1 || len(h.Tags[0].Max) != 1 || h.Tags[0].Max[0] != float32(*tag.Value) {
			t.Fatalf("history of %s at %d is %+v, the alarm says %v", tag.Tag, opened.TS, h.Tags, *tag.Value)
		}
	}

	// SSE: everything after seq 2, then a live acknowledgement of another incident.
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, base+"/stream", nil)
	req.Header.Set("Last-Event-ID", "2")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = resp.Body.Close() }()
	r := bufio.NewReader(resp.Body)
	all, err := svc.Store.EventsSince(ctx, 2, 10_000)
	if err != nil {
		t.Fatal(err)
	}
	var ids []string
	for len(ids) < len(all) {
		ids = append(ids, readSSEID(t, r))
	}
	if ids[0] != "3" {
		t.Fatalf("stream resumed at %s, want 3", ids[0])
	}
	other := list.Incidents[1].ID
	if resp, err := http.Post(base+"/incidents/"+other+"/ack", "application/json",
		strings.NewReader(`{"operator":"sam","verdict":"false_alarm"}`)); err != nil || resp.StatusCode != 201 {
		t.Fatalf("second ack: %v %v", resp, err)
	}
	live := readSSEID(t, r)
	if live != fmt.Sprint(all[len(all)-1].Seq+1) {
		t.Fatalf("live event id %s after %d", live, all[len(all)-1].Seq)
	}

	for _, u := range []string{"/incidents?status=bogus", "/incidents?limit=0", "/stream?after=-1"} {
		resp, err := http.Get(base + u)
		if err != nil {
			t.Fatal(err)
		}
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusBadRequest {
			t.Errorf("%s: %d, want 400", u, resp.StatusCode)
		}
	}
	var limited struct{ Incidents []store.Incident }
	getJSON(t, base+"/incidents?limit=1&plant=plant-001", &limited)
	if len(limited.Incidents) != 1 || limited.Incidents[0].Plant != "plant-001" {
		t.Fatalf("limit/plant filter: %+v", limited.Incidents)
	}

	var ready map[string]any
	getJSON(t, base+"/readyz", &ready)
	if ready["ready"] != true {
		t.Fatalf("not ready: %v", ready)
	}
	mresp, err := http.Get(base + "/metrics")
	if err != nil {
		t.Fatal(err)
	}
	mb, _ := io.ReadAll(mresp.Body)
	_ = mresp.Body.Close()
	for _, want := range []string{"alerts_frames_total", "alerts_sensor_to_visible_seconds", `alerts_operator_verdicts_total{verdict="false_alarm"} 1`, "http_requests_total"} {
		if !strings.Contains(string(mb), want) {
			t.Errorf("/metrics lacks %s", want)
		}
	}
	cancel()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}

func getJSON(t *testing.T, url string, v any) {
	t.Helper()
	resp, err := http.Get(url) //nolint:gosec,noctx // test server
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = resp.Body.Close() }()
	if err := json.NewDecoder(resp.Body).Decode(v); err != nil {
		t.Fatal(err)
	}
}

func readSSEID(t *testing.T, r *bufio.Reader) string {
	t.Helper()
	for {
		line, err := r.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		if id, ok := strings.CutPrefix(strings.TrimSpace(line), "id: "); ok {
			return id
		}
	}
}

// TestRestartResumesExactly: a run stopped half way and restarted on the same store ends with the same log as
// an uninterrupted run (graceful stop; the SIGKILL version is the chaos test in cmd/alerts).
func TestRestartResumesExactly(t *testing.T) {
	ref := testConfig(t, 2, 400, 0)
	if err := Run(context.Background(), ref, quiet(), nil); err != nil {
		t.Fatal(err)
	}
	c := testConfig(t, 2, 400, 2000)
	// Interrupt once the first event is in the log: a fixed timeout raced the store's start-up on slow runners.
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	interrupt := func(svc *Service) {
		go func() {
			defer cancel()
			for ctx.Err() == nil {
				if evs, err := svc.Store.EventsSince(ctx, 0, 1); err != nil || len(evs) > 0 {
					return
				}
				time.Sleep(time.Millisecond)
			}
		}()
	}
	if err := Run(ctx, c, quiet(), interrupt); err != nil {
		t.Fatal(err)
	}
	cancel()
	if partial, full := len(logOf(t, c.StorePath)), len(logOf(t, ref.StorePath)); partial >= full {
		t.Fatalf("the first run was not interrupted: %d of %d events", partial, full)
	}
	if err := Run(context.Background(), c, quiet(), nil); err != nil {
		t.Fatal(err)
	}
	if a, b := logOf(t, ref.StorePath), logOf(t, c.StorePath); !slices.Equal(a, b) {
		t.Fatalf("restarted log differs: %d vs %d events", len(a), len(b))
	}
}

// logOf returns every event as canonical JSON, sorted (the order plants interleave in is not deterministic).
func logOf(t *testing.T, path string) []string {
	t.Helper()
	st, err := store.Open(context.Background(), path, nil)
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
	if len(out) == 0 {
		t.Fatal("empty log")
	}
	return out
}

// TestPerSiteChampion: a plant with its own calibration is scored on its own line, and every event it emits
// carries its own pins; the other plant keeps the global champion. /readyz lists both.
func TestPerSiteChampion(t *testing.T) {
	c := testConfig(t, 2, 200, 0)
	b, err := os.ReadFile(golden + "frozen_params.json")
	if err != nil {
		t.Fatal(err)
	}
	site := strings.Replace(string(b), `"k": 0.7937005259840997`, `"k": 1.25`, 1)
	if site == string(b) {
		t.Fatal("fixture k not found")
	}
	sitePath := filepath.Join(t.TempDir(), "site_frozen.json")
	if err := os.WriteFile(sitePath, []byte(site), 0o600); err != nil {
		t.Fatal(err)
	}
	c.Plants[1].Champion = &config.Champion{DatasetVersion: "21.03", Artifact: c.Artifact, Frozen: pin(t, sitePath)}
	chs, err := champions(c)
	if err != nil {
		t.Fatal(err)
	}
	def, own := chs[c.ChampionFor(c.Plants[0])], chs[c.ChampionFor(c.Plants[1])]
	if def.Ref.ParamsSHA256 == own.Ref.ParamsSHA256 || own.Ref.K != 1.25 {
		t.Fatalf("site champion not distinct: %+v vs %+v", def.Ref, own.Ref)
	}
	info := modelInfo(c, chs)["plants"].(map[string]any)
	if got := info["plant-001"].(map[string]any)["ref"].(incident.ModelRef); got != own.Ref {
		t.Fatalf("readyz plant-001 ref = %+v", got)
	}
	if err := Run(context.Background(), c, quiet(), nil); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(context.Background(), c.StorePath, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	evs, err := st.EventsSince(context.Background(), 0, 1_000_000)
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]int{}
	for _, e := range evs {
		want := def
		if e.Event.Plant == "plant-001" {
			want = own
		}
		if e.Event.Model != want.Ref || e.Event.Line != want.Line {
			t.Fatalf("%s %s: model %+v line %v, want %+v line %v", e.Event.Plant, e.Event.Kind, e.Event.Model,
				e.Event.Line, want.Ref, want.Line)
		}
		seen[e.Event.Plant]++
	}
	if seen["plant-000"] == 0 || seen["plant-001"] == 0 {
		t.Fatalf("both plants should alert: %v", seen)
	}
}

const goldenChecks = "../../../../contracts/fixtures/check_scorer/21.03/"

func checksConfig(t *testing.T) *config.Config {
	t.Helper()
	c := testConfig(t, 0, 0, 0)
	c.Artifact, c.Frozen = pin(t, goldenChecks+"check_scorer.json"), pin(t, goldenChecks+"frozen_checks.json")
	c.Plants = []config.Plant{{ID: "hai-test1", Source: config.Source{Kind: "parquet",
		SplitDir: "../../../../contracts/fixtures/sensor_frame/21.03/test1"}}}
	return c
}

// TestControlChecksRunAsTested: the service serves the checks with the alarm rule they were tested with (open on
// the first second above the line, stay on for the hold), whatever the engine config says, and names what failed.
func TestControlChecksRunAsTested(t *testing.T) {
	c := checksConfig(t)
	if err := Run(context.Background(), c, quiet(), nil); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(context.Background(), c.StorePath, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	events, err := st.EventsSince(context.Background(), 0, 100)
	if err != nil {
		t.Fatal(err)
	}
	// test1_reference.csv is over the line in 126, 92, 2 and 13 s runs with 18, 15 and 20 s between: one alarm at
	// a hold of 30 s.
	if len(events) < 2 {
		t.Fatalf("%d events", len(events))
	}
	opened, cleared := events[0].Event, events[len(events)-1].Event
	if opened.Kind != incident.Opened || opened.TS != opened.StartTS {
		t.Fatalf("opened %+v: want the first second above the line", opened)
	}
	if cleared.Kind != incident.Cleared || cleared.IncidentID != opened.IncidentID || cleared.TS-cleared.EndTS != 31_000 {
		t.Fatalf("cleared %+v: want 31 s after the last second above the line", cleared)
	}
	if got := (cleared.EndTS - cleared.StartTS) / 1000; got != 126+18+92+15+2+20+13-1 {
		t.Fatalf("the alarm lasted %d s", got)
	}
	ev := opened.Evidence
	if ev == nil || len(ev.Checks) == 0 || ev.Checks[0].Loop == "" || ev.Checks[0].Tag != ev.TopTags[0].Tag {
		t.Fatalf("the alarm does not name its check: %+v", ev)
	}
}

func TestControlChecksAreRefusedWithAnotherRuleOrPlant(t *testing.T) {
	c := checksConfig(t)
	b, err := os.ReadFile(c.Frozen.Path)
	if err != nil {
		t.Fatal(err)
	}
	other := filepath.Join(t.TempDir(), "frozen.json")
	text := strings.Replace(string(b), `"checks_sha256": "`, `"checks_sha256": "00`, 1)
	if err := os.WriteFile(other, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	c.Frozen = pin(t, other)
	if err := Run(context.Background(), c, quiet(), nil); err == nil || !strings.Contains(err.Error(), "was chosen for checks") {
		t.Fatalf("a line chosen for other checks: %v", err)
	}
	c = checksConfig(t)
	c.Plants[0].Source = config.Source{Kind: "synth", Frames: 10}
	if err := Run(context.Background(), c, quiet(), nil); err == nil || !strings.Contains(err.Error(), "needs a PCA champion") {
		t.Fatalf("a synthetic plant under the checks: %v", err)
	}
}

// TestNoEngineSettingChangesTheTestedRule: neither parity mode nor hold_on_nan may shorten the hold.
func TestNoEngineSettingChangesTheTestedRule(t *testing.T) {
	ch, err := loadChampion(checksConfig(t).ChampionFor(config.Plant{}))
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range []config.Engine{{Parity: true}, {OpenAfterS: 9, ClearRatio: 0.5, ClearAfterS: 5, HighRatio: 2}} {
		p := ch.Params(e)
		if p.Line != 2.5 || p.OpenAfterS != 1 || p.ClearRatio != 1 || p.ClearAfterS != 31 || !p.HoldOnNaN {
			t.Errorf("%+v gives %+v", e, p)
		}
	}
}
