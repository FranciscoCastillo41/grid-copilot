package api

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"math"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/history"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/pipeline"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// ready is a pipeline with one plant whose history holds seconds 0..9 (tag i reads 100*i + second).
type ready struct{ window *history.Window }

func newReady() ready {
	w := history.New(3600)
	for s := range 10 {
		v := float64(s)
		w.Append(int64(s)*1000, v/2, []float64{v, 100 + v, math.NaN()})
	}
	return ready{window: w}
}

func (r ready) History(string) *history.Window { return r.window }

func (ready) Status() (map[string]string, bool) { return map[string]string{"p1": "running"}, true }

func (ready) Plants() map[string]pipeline.PlantStatus {
	return map[string]pipeline.PlantStatus{"p1": {State: "running", LastFrameTS: 9_000,
		LastFrameAt: time.UnixMilli(1_700_000_000_000), Frames: 10, OpenIncident: fmt.Sprintf("%024x", 5)}}
}

func hash(tok string) string {
	s := sha256.Sum256([]byte(tok))
	return hex.EncodeToString(s[:])
}

type fixture struct {
	srv   *httptest.Server
	store *store.Store
	hub   *pipeline.Hub
	ids   []string
}

func setup(t *testing.T, tokens []Token) *fixture {
	t.Helper()
	ctx := context.Background()
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = st.Close() })
	f := &fixture{store: st, hub: pipeline.NewHub(nil)}
	var evs []incident.Event
	for i := range 5 {
		id := fmt.Sprintf("%024x", i+1)
		f.ids = append(f.ids, id)
		evs = append(evs, incident.Event{Schema: incident.AlertSchema, IncidentID: id, Kind: incident.Opened,
			Plant: "p1", TS: int64(10_000 + i*1000), StartTS: int64(9_000 + i*1000), Severity: incident.High,
			Peak: 6, Line: 2, Evidence: &incident.Evidence{TopTags: nil}})
	}
	if _, err := st.Apply(ctx, []store.Commit{{Events: evs}}, nil); err != nil {
		t.Fatal(err)
	}
	s := &Server{Store: st, Hub: f.hub, Pipeline: newReady(), Metrics: metrics.New(),
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Heartbeat: time.Hour, StreamTimeout: time.Minute,
		Tokens: tokens,
		Now:    func() time.Time { return time.UnixMilli(1_700_000_002_500) },
		Models: map[string]PlantModel{"p1": {Line: 2, TimeZone: "Asia/Seoul", Tags: []scorer.Normal{
			{Tag: "P1_FT03", Used: true, Mean: 310.25, Std: 12.5}, {Tag: "P2_OnOff"}, {Tag: "X_unknown", Mean: 5, Std: 2},
		}}},
		TagInfo: map[string]TagInfo{"P1_FT03": {Description: "Measured flowrate of the return water tank",
			Range: &[2]float64{0, 2500}}, "P2_OnOff": {Description: "On or off (role inferred)"}}}
	f.srv = httptest.NewServer(s.Handler())
	t.Cleanup(f.srv.Close)
	return f
}

// clear ends an incident's alarm, as the engine would, so it can be resolved.
func (f *fixture) clear(t *testing.T, id string) {
	t.Helper()
	ev := incident.Event{Schema: incident.AlertSchema, IncidentID: id, Kind: incident.Cleared, Plant: "p1",
		TS: 60_000, StartTS: 9_000, EndTS: 50_000, Severity: incident.High, Peak: 6, Line: 2,
		Reason: incident.ReasonBelowLine}
	if _, err := f.store.Apply(context.Background(), []store.Commit{{Events: []incident.Event{ev}}}, nil); err != nil {
		t.Fatal(err)
	}
}

func (f *fixture) do(t *testing.T, method, path, token, body string) (*http.Response, []byte) {
	t.Helper()
	req, _ := http.NewRequestWithContext(context.Background(), method, f.srv.URL+path, strings.NewReader(body))
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	return resp, b
}

func TestProblemDetails(t *testing.T) {
	f := setup(t, nil)
	cases := []struct{ method, path, body, code string }{
		{"GET", "/incidents?status=bogus", "", "invalid_status"},
		{"GET", "/incidents?severity=medium", "", "invalid_severity"},
		{"GET", "/incidents?limit=0", "", "invalid_limit"},
		{"GET", "/incidents?opened_since_ms=x", "", "invalid_time"},
		{"GET", "/incidents?view=everything", "", "invalid_view"},
		{"GET", "/incidents?cursor=%21%21", "", "invalid_cursor"},
		{"GET", "/incidents/ffffffffffffffffffffffff", "", "incident_not_found"},
		{"POST", "/incidents/" + f.ids[0] + "/ack", `{"operator":""}`, "invalid_operator"},
		{"POST", "/incidents/" + f.ids[0] + "/ack", `{"operator":"a","verdict":"maybe"}`, "invalid_verdict"},
		{"POST", "/incidents/" + f.ids[0] + "/ack", `not json`, "invalid_body"},
		{"POST", "/incidents/" + f.ids[0] + "/verdict", `{"operator":"a"}`, "invalid_verdict"},
		{"POST", "/incidents/" + f.ids[0] + "/resolve", `{"operator":"a","extra":1}`, "invalid_body"},
		{"POST", "/incidents/" + f.ids[0] + "/explanations", `{"explanation":"text"}`, "invalid_explanation"},
		{"POST", "/incidents/" + f.ids[0] + "/explanations", `{"explanation":{"summary":"no schema"}}`, "invalid_explanation"},
		{"POST", "/incidents/ffffffffffffffffffffffff/verdict", `{"operator":"a","verdict":"real"}`, "incident_not_found"},
		{"POST", "/incidents/" + f.ids[1] + "/resolve", `{"operator":"a"}`, "incident_active"},
		{"GET", "/plants/nope/tags", "", "plant_not_found"},
		{"GET", "/plants/nope/history", "", "plant_not_found"},
		{"GET", "/plants/p1/history?tags=P1_FT03,NOPE", "", "unknown_tag"},
		{"GET", "/plants/p1/history?tags=" + strings.TrimSuffix(strings.Repeat("P1_FT03,", 17), ","), "", "too_many_tags"},
		{"GET", "/plants/p1/history?max_points=1", "", "invalid_max_points"},
		{"GET", "/plants/p1/history?tags=P1_FT03,", "", "unknown_tag"},
		{"GET", "/plants/p1/history?tags=,P1_FT03", "", "unknown_tag"},
		{"GET", "/plants/p1/history?max_points=2001", "", "invalid_max_points"},
		{"GET", "/plants/p1/history?from_ts_ms=x", "", "invalid_time"},
		{"GET", "/plants/p1/history?from_ts_ms=5000&to_ts_ms=4000", "", "invalid_time"},
		{"GET", "/stream?after=-1", "", "invalid_after"},
		{"GET", "/nope", "", "route_not_found"},
	}
	var spec struct {
		Components struct {
			Schemas struct {
				Problem struct {
					Properties struct {
						Code struct{ Enum []string }
					}
				}
			}
		}
	}
	if err := json.Unmarshal(OpenAPI, &spec); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		if !slices.Contains(spec.Components.Schemas.Problem.Properties.Code.Enum, c.code) {
			t.Errorf("code %s is not in the contract", c.code)
		}
		resp, b := f.do(t, c.method, c.path, "", c.body)
		var p Problem
		if err := json.Unmarshal(b, &p); err != nil {
			t.Fatalf("%s %s: %v %s", c.method, c.path, err, b)
		}
		if resp.Header.Get("Content-Type") != "application/problem+json" || p.Code != c.code ||
			p.Status != resp.StatusCode || p.Type != "urn:grid-copilot:alerts:problem:"+c.code || p.Instance == "" {
			t.Errorf("%s %s: %d %s %+v", c.method, c.path, resp.StatusCode, resp.Header.Get("Content-Type"), p)
		}
	}
}

func TestScopes(t *testing.T) {
	f := setup(t, []Token{{Name: "reader", SHA256: hash("r-token"), Scope: ScopeRead},
		{Name: "console", SHA256: hash("a-token"), Scope: ScopeAck},
		{Name: "copilot", SHA256: hash("n-token"), Scope: ScopeAnnotate}})
	f.clear(t, f.ids[0])
	inc := "/incidents/" + f.ids[0]
	ack, verdict, resolve, explain := inc+"/ack", inc+"/verdict", inc+"/resolve", inc+"/explanations"
	cases := []struct {
		method, path, token string
		want                int
	}{
		{"GET", "/incidents", "", 401},
		{"GET", "/incidents", "wrong", 401},
		{"GET", "/incidents", "r-token", 200},
		{"GET", "/plants", "n-token", 200},
		{"GET", "/plants/p1/history", "", 401},
		{"GET", "/plants/p1/history", "r-token", 200},
		{"POST", ack, "r-token", 403}, // an agent can read but not acknowledge
		{"POST", ack, "n-token", 403}, // the copilot can annotate but never acknowledge
		{"POST", verdict, "n-token", 403},
		{"POST", resolve, "n-token", 403},
		{"POST", explain, "r-token", 403},
		{"POST", explain, "a-token", 403}, // an operator console cannot write as the copilot
		{"POST", explain, "n-token", 201},
		{"POST", ack, "a-token", 201},
		{"POST", verdict, "a-token", 201},
		{"POST", resolve, "a-token", 201},
		{"POST", "/incidents/" + f.ids[1] + "/resolve", "a-token", 409}, // still in alarm
		{"GET", "/healthz", "", 200},
		{"GET", "/readyz", "", 200},
		{"GET", "/openapi.json", "", 200},
	}
	for _, c := range cases {
		body := `{"operator":"dana","verdict":"real"}`
		if strings.HasSuffix(c.path, "/verdict") { // a different verdict from the ack's, so it is written
			body = `{"operator":"dana","verdict":"false_alarm"}`
		}
		if strings.HasSuffix(c.path, "/explanations") {
			body = `{"explanation":{"schema":"explanation.v1","summary":"P1_FT03 read 412.5"}}`
		}
		resp, b := f.do(t, c.method, c.path, c.token, body)
		if resp.StatusCode != c.want {
			t.Errorf("%s %s token=%q: %d %s, want %d", c.method, c.path, c.token, resp.StatusCode, b, c.want)
		}
	}
}

func TestPaginationAndSummary(t *testing.T) {
	f := setup(t, nil)
	var seen []string
	path := "/incidents?limit=2&view=summary"
	for range 5 {
		resp, b := f.do(t, "GET", path, "", "")
		if resp.StatusCode != 200 {
			t.Fatalf("%d %s", resp.StatusCode, b)
		}
		var page struct {
			Incidents  []store.Summary `json:"incidents"`
			NextCursor *string         `json:"next_cursor"`
		}
		if err := json.Unmarshal(b, &page); err != nil {
			t.Fatal(err)
		}
		for _, s := range page.Incidents {
			if s.PeakOverLine != 3 || s.Start == "" {
				t.Fatalf("summary %+v", s)
			}
			seen = append(seen, s.ID)
		}
		if page.NextCursor == nil {
			break
		}
		path = "/incidents?limit=2&view=summary&cursor=" + *page.NextCursor
	}
	if len(seen) != 5 || seen[0] != f.ids[4] || seen[4] != f.ids[0] {
		t.Fatalf("pages %v", seen)
	}
	_, b := f.do(t, "GET", "/incidents/"+f.ids[0]+"?view=summary", "", "")
	if len(b) > 400 || !bytes.Contains(b, []byte(`"peak_over_line":3`)) {
		t.Fatalf("summary is %d bytes: %s", len(b), b)
	}
}

// A proxy may hold the headers until the body starts, so a stream with nothing to send yet must still say something.
func TestQuietStreamStartsAtOnce(t *testing.T) {
	f := setup(t, nil)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, f.srv.URL+"/stream?after=5", nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = resp.Body.Close() }()
	if line, err := bufio.NewReader(resp.Body).ReadString('\n'); err != nil || line != ": connected\n" {
		t.Fatalf("first line %q %v", line, err)
	}
}

// TestStreamIsInLogOrder: an event committed earlier but published later (an ack racing the pipeline)
// still reaches a live client, in seq order.
func TestStreamIsInLogOrder(t *testing.T) {
	f := setup(t, nil)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, f.srv.URL+"/stream?after=5", nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = resp.Body.Close() }()
	r := bufio.NewReader(resp.Body)
	// Commit seq 6 (ack) and 7 (pipeline), but publish only the later one.
	if _, _, err := f.store.Record(ctx, f.ids[0], store.Action{Kind: incident.Acknowledged, Operator: "dana", Note: "", Verdict: ""}); err != nil {
		t.Fatal(err)
	}
	later, err := f.store.Apply(ctx, []store.Commit{{Events: []incident.Event{{Schema: incident.AlertSchema,
		IncidentID: f.ids[1], Kind: incident.Cleared, Plant: "p1", TS: 50_000, EndTS: 40_000, Severity: incident.High,
		Line: 2}}}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	f.hub.Publish(later...)
	var ids []string
	for len(ids) < 2 {
		line, err := r.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		if id, ok := strings.CutPrefix(strings.TrimSpace(line), "id: "); ok {
			ids = append(ids, id)
		}
	}
	if ids[0] != "6" || ids[1] != "7" {
		t.Fatalf("stream ids %v, want [6 7]", ids)
	}
}

func TestOpenAPIMatchesContractAndRoutes(t *testing.T) {
	contract, err := os.ReadFile("../../../../contracts/alerts_api/openapi.json")
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(contract, OpenAPI) {
		t.Fatal("internal/api/openapi.json differs from contracts/alerts_api/openapi.json: run go generate ./internal/api")
	}
	var spec struct {
		OpenAPI string                                `json:"openapi"`
		Paths   map[string]map[string]json.RawMessage `json:"paths"`
	}
	if err := json.Unmarshal(OpenAPI, &spec); err != nil {
		t.Fatal(err)
	}
	routes := []string{"GET /incidents", "GET /incidents/{id}", "POST /incidents/{id}/ack",
		"POST /incidents/{id}/verdict", "POST /incidents/{id}/resolve", "POST /incidents/{id}/explanations",
		"GET /plants", "GET /plants/{id}/tags", "GET /plants/{id}/history", "GET /stream", "GET /healthz", "GET /readyz", "GET /openapi.json",
		"GET /metrics"}
	for _, r := range routes {
		method, path, _ := strings.Cut(r, " ")
		if _, ok := spec.Paths[path][strings.ToLower(method)]; !ok {
			t.Errorf("route %s is not documented", r)
		}
	}
	n := 0
	for _, ops := range spec.Paths {
		n += len(ops)
	}
	if spec.OpenAPI != "3.1.0" || n != len(routes) {
		t.Fatalf("openapi %s documents %d operations, the server has %d", spec.OpenAPI, n, len(routes))
	}
}

// TestOperatorLifecycle: acknowledge as unsure, revise the verdict, explain, resolve. Each repeat is a 200 with
// the standing event, every write names its token, and the incident view folds them.
func TestOperatorLifecycle(t *testing.T) {
	f := setup(t, []Token{{Name: "console", SHA256: hash("a-token"), Scope: ScopeAck},
		{Name: "copilot", SHA256: hash("n-token"), Scope: ScopeAnnotate}})
	inc := "/incidents/" + f.ids[0]
	steps := []struct {
		path, token, body string
		want              int
	}{
		{inc + "/resolve", "a-token", `{"operator":"sam"}`, 409}, // still in alarm; cleared below
		{inc + "/ack", "a-token", `{"operator":"dana","verdict":"unsure"}`, 201},
		{inc + "/ack", "a-token", `{"operator":"sam"}`, 200},
		{inc + "/verdict", "a-token", `{"operator":"dana","verdict":"unsure"}`, 200},
		{inc + "/verdict", "a-token", `{"operator":"sam","verdict":"false_alarm","note":"flow meter drift"}`, 201},
		{inc + "/explanations", "n-token", `{"explanation":{"schema":"explanation.v1","summary":"s"}}`, 201},
		{inc + "/explanations", "n-token", `{"explanation": {"summary": "s", "schema": "explanation.v1"}}`, 200},
		{inc + "/resolve", "a-token", `{"operator":"sam","note":"meter recalibrated"}`, 201},
		{inc + "/resolve", "a-token", `{"operator":"kim"}`, 200},
	}
	for _, s := range steps {
		resp, b := f.do(t, "POST", s.path, s.token, s.body)
		if resp.StatusCode != s.want {
			t.Fatalf("POST %s %s: %d %s, want %d", s.path, s.body, resp.StatusCode, b, s.want)
		}
		if s.want == http.StatusConflict {
			f.clear(t, f.ids[0])
			continue
		}
		var st store.Stored
		if err := json.Unmarshal(b, &st); err != nil || len(st.Event.TraceID) != 32 || st.Event.Client == "" {
			t.Fatalf("POST %s: %s (%v)", s.path, b, err)
		}
	}
	_, b := f.do(t, "GET", inc, "a-token", "")
	var got store.Incident
	if err := json.Unmarshal(b, &got); err != nil {
		t.Fatal(err)
	}
	if got.Status != store.StatusResolved || got.Verdict != "false_alarm" || got.VerdictBy != "sam" ||
		got.ResolvedBy != "sam" || got.Explanations != 1 || len(got.Events) != 6 {
		t.Fatalf("incident %+v", got)
	}
	_, b = f.do(t, "GET", "/incidents?status=resolved&view=summary", "a-token", "")
	if !bytes.Contains(b, []byte(f.ids[0])) || !bytes.Contains(b, []byte(`"explanations":1`)) {
		t.Fatalf("status=resolved: %s", b)
	}
}

func TestPlantsAndTags(t *testing.T) {
	f := setup(t, nil)
	_, b := f.do(t, "GET", "/plants", "", "")
	var plants struct {
		Plants []map[string]any `json:"plants"`
	}
	if err := json.Unmarshal(b, &plants); err != nil || len(plants.Plants) != 1 {
		t.Fatalf("plants %s %v", b, err)
	}
	p := plants.Plants[0]
	if p["id"] != "p1" || p["state"] != "running" || p["last_frame_age_s"] != 2.5 ||
		p["last_frame_at"] != "2023-11-14T22:13:20Z" || p["open_incident"] != f.ids[4] || p["line"] != 2.0 ||
		p["time_zone"] != "Asia/Seoul" {
		t.Fatalf("plant %v", p)
	}
	_, b = f.do(t, "GET", "/plants/p1/tags", "", "")
	var tags struct {
		Plant string    `json:"plant"`
		Tags  []TagView `json:"tags"`
	}
	if err := json.Unmarshal(b, &tags); err != nil || len(tags.Tags) != 3 {
		t.Fatalf("tags %s %v", b, err)
	}
	ft, off, unknown := tags.Tags[0], tags.Tags[1], tags.Tags[2]
	if ft.Tag != "P1_FT03" || !ft.UsedByModel || *ft.NormalMean != 310.25 || *ft.NormalStd != 12.5 ||
		*ft.Description != "Measured flowrate of the return water tank" || ft.Process != "P1 boiler" || ft.Range[1] != 2500 {
		t.Fatalf("used tag %+v", ft)
	}
	if off.UsedByModel || off.NormalMean != nil || *off.Description != "On or off (role inferred)" || off.Range != nil || off.Process != "P2 turbine" {
		t.Fatalf("unused tag %+v", off)
	}
	if unknown.Process != "unknown" || unknown.UsedByModel || *unknown.NormalMean != 5 || *unknown.NormalStd != 2 {
		t.Fatalf("unknown prefix %+v", unknown)
	}
}

// TestPlantHistory: the exact JSON a chart gets, with a missing reading as null, never 0.
func TestPlantHistory(t *testing.T) {
	f := setup(t, nil)
	cases := []struct{ query, want string }{
		{"?tags=P2_OnOff,X_unknown&from_ts_ms=8000&to_ts_ms=10000",
			`{"plant":"p1","oldest_ts_ms":0,"newest_ts_ms":9000,"start_ts_ms":8000,"step_s":1,"line":2,` +
				`"score":{"min":[4,4.5],"max":[4,4.5]},"tags":[` +
				`{"tag":"P2_OnOff","min":[108,109],"max":[108,109]},` +
				`{"tag":"X_unknown","min":[null,null],"max":[null,null]}]}`},
		// The part of the range that is held, in at most three points (5 s each, so two).
		{"?tags=P1_FT03&max_points=3&from_ts_ms=0",
			`{"plant":"p1","oldest_ts_ms":0,"newest_ts_ms":9000,"start_ts_ms":0,"step_s":5,"line":2,` +
				`"score":{"min":[0,2.5],"max":[2,4.5]},"tags":[{"tag":"P1_FT03","min":[0,5],"max":[4,9]}]}`},
	}
	for _, c := range cases {
		resp, b := f.do(t, "GET", "/plants/p1/history"+c.query, "", "")
		if got := strings.TrimSpace(string(b)); resp.StatusCode != 200 || got != c.want {
			t.Errorf("%s: %d\n got %s\nwant %s", c.query, resp.StatusCode, got, c.want)
		}
	}
}

// TestHistoryBeforeTheFirstFrame: nothing held yet is an empty chart, not an error and not a row of zeros.
func TestHistoryBeforeTheFirstFrame(t *testing.T) {
	s := &Server{Pipeline: ready{window: history.New(3600)}, Metrics: metrics.New(),
		Models: map[string]PlantModel{"p1": {Line: 2, Tags: []scorer.Normal{{Tag: "P1_FT03"}}}}}
	rec := httptest.NewRecorder()
	s.Handler().ServeHTTP(rec, httptest.NewRequestWithContext(context.Background(), "GET",
		"/plants/p1/history?tags=P1_FT03", nil))
	want := `{"plant":"p1","oldest_ts_ms":null,"newest_ts_ms":null,"start_ts_ms":null,"step_s":1,"line":2,` +
		`"score":{"min":[],"max":[]},"tags":[{"tag":"P1_FT03","min":[],"max":[]}]}`
	if got := strings.TrimSpace(rec.Body.String()); rec.Code != 200 || got != want {
		t.Fatalf("%d %s", rec.Code, got)
	}
}

// events opens the stream and returns its lines as they arrive.
func (f *fixture) events(t *testing.T, path, lastID string) <-chan string {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	t.Cleanup(cancel)
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, f.srv.URL+path, nil)
	if lastID != "" {
		req.Header.Set("Last-Event-ID", lastID)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	lines := make(chan string)
	go func() {
		defer close(lines)
		defer func() { _ = resp.Body.Close() }()
		for sc := bufio.NewScanner(resp.Body); sc.Scan(); {
			select {
			case lines <- sc.Text():
			case <-ctx.Done():
				return
			}
		}
	}()
	return lines
}

// next is the first line with the prefix; it fails when the stream ends or stays quiet for 5 s.
func next(t *testing.T, lines <-chan string, prefix string) string {
	t.Helper()
	for l := range lines {
		if strings.HasPrefix(l, prefix) {
			return l
		}
	}
	t.Fatalf("the stream sent no %q", prefix)
	return ""
}

// TestStreamResumesAndFollows: a client that reconnects gets what it missed (its Last-Event-ID wins over the URL it
// first used) and then an operator's action at once, without waiting for a heartbeat.
func TestStreamResumesAndFollows(t *testing.T) {
	f := setup(t, nil)
	lines := f.events(t, "/stream?after=1", "4")
	if got := next(t, lines, "id: "); got != "id: 5" {
		t.Fatalf("resumed at %q, want id: 5", got)
	}
	f.do(t, http.MethodPost, "/incidents/"+f.ids[0]+"/ack", "", `{"operator":"dana"}`)
	if got := next(t, lines, "id: "); got != "id: 6" {
		t.Fatalf("after an ack: %q, want id: 6", got)
	}
}

// TestStreamSendsALongBacklog: more events than one read of the log holds still arrive without a nudge.
func TestStreamSendsALongBacklog(t *testing.T) {
	f := setup(t, nil)
	evs := make([]incident.Event, 600)
	for i := range evs {
		evs[i] = incident.Event{Schema: incident.AlertSchema, IncidentID: fmt.Sprintf("x%d", i), Kind: incident.Opened,
			Plant: "p1", TS: 1, Severity: incident.Low}
	}
	if _, err := f.store.Apply(context.Background(), []store.Commit{{Events: evs}}, nil); err != nil {
		t.Fatal(err)
	}
	lines := f.events(t, "/stream", "")
	for want := 1; want <= 605; want++ {
		if got := next(t, lines, "id: "); got != fmt.Sprintf("id: %d", want) {
			t.Fatalf("got %q, want id: %d", got, want)
		}
	}
}

// TestStreamDropsAClientThatStopsReading: it would otherwise hold a goroutine, a socket and shutdown.
func TestStreamDropsAClientThatStopsReading(t *testing.T) {
	st, err := store.Open(context.Background(), filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	evs := make([]incident.Event, 500) // about 16 MB: more than the socket buffers hold
	for i := range evs {
		evs[i] = incident.Event{Schema: incident.AlertSchema, IncidentID: fmt.Sprintf("x%d", i), Kind: incident.Opened,
			Plant: "p1", TS: 1, Severity: incident.Low, Note: strings.Repeat("a", 32<<10)}
	}
	if _, err := st.Apply(context.Background(), []store.Commit{{Events: evs}}, nil); err != nil {
		t.Fatal(err)
	}
	s := &Server{Store: st, Hub: pipeline.NewHub(nil), Pipeline: newReady(), Metrics: metrics.New(),
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Heartbeat: time.Hour, StreamTimeout: 100 * time.Millisecond}
	ended := make(chan struct{})
	h := s.Handler()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer close(ended)
		h.ServeHTTP(w, r)
	}))
	defer srv.Close()
	conn, err := (&net.Dialer{}).DialContext(context.Background(), "tcp", srv.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = conn.Close() }()
	if _, err := io.WriteString(conn, "GET /stream HTTP/1.1\r\nHost: x\r\n\r\n"); err != nil {
		t.Fatal(err)
	}
	select {
	case <-ended:
	case <-time.After(10 * time.Second):
		t.Fatal("the handler still waits for a client that never reads")
	}
}

type failed struct{ ready }

func (failed) Status() (map[string]string, bool) { return map[string]string{"p1": "failed: x"}, false }

// TestReadyz: not ready while a plant has failed or the store is gone.
func TestReadyz(t *testing.T) {
	for _, c := range []struct {
		name     string
		pipeline Status
		storeUp  bool
		want     int
	}{
		{"all well", newReady(), true, http.StatusOK},
		{"a plant failed", failed{newReady()}, true, http.StatusServiceUnavailable},
		{"no store", newReady(), false, http.StatusServiceUnavailable},
	} {
		t.Run(c.name, func(t *testing.T) {
			st, err := store.Open(context.Background(), filepath.Join(t.TempDir(), "a.db"), nil)
			if err != nil {
				t.Fatal(err)
			}
			if c.storeUp {
				defer func() { _ = st.Close() }()
			} else {
				_ = st.Close()
			}
			s := &Server{Store: st, Hub: pipeline.NewHub(nil), Pipeline: c.pipeline, Metrics: metrics.New(),
				Log: slog.New(slog.NewTextHandler(io.Discard, nil))}
			w := httptest.NewRecorder()
			s.Handler().ServeHTTP(w, httptest.NewRequestWithContext(context.Background(), http.MethodGet, "/readyz", nil))
			if w.Code != c.want {
				t.Fatalf("status %d, want %d", w.Code, c.want)
			}
		})
	}
}

// TestLimits: the largest page is served; an over-long name or body is refused.
func TestLimits(t *testing.T) {
	f := setup(t, nil)
	ack := "/incidents/" + f.ids[0] + "/ack"
	for _, c := range []struct {
		method, path, body string
		want               int
	}{
		{http.MethodGet, "/incidents?limit=1000", "", http.StatusOK},
		{http.MethodPost, ack, `{"operator":"` + strings.Repeat("a", 101) + `"}`, http.StatusBadRequest},
		{http.MethodPost, ack, `{"operator":"a"` + strings.Repeat(" ", 9000) + `}`, http.StatusBadRequest},
	} {
		if resp, body := f.do(t, c.method, c.path, "", c.body); resp.StatusCode != c.want {
			t.Errorf("%s %s: %d, want %d: %.200s", c.method, c.path, resp.StatusCode, c.want, body)
		}
	}
	if _, body := f.do(t, http.MethodGet, "/incidents?opened_since_ms=11000&opened_until_ms=13000&view=summary", "", ""); strings.Count(string(body), `"plant"`) != 2 {
		t.Errorf("a time range from the 2nd to before the 4th incident holds 2, got %s", body)
	}
}
