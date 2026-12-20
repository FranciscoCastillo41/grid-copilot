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
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/pipeline"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

type ready struct{}

func (ready) Status() (map[string]string, bool) { return map[string]string{"p1": "running"}, true }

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
	s := &Server{Store: st, Hub: f.hub, Pipeline: ready{}, Metrics: metrics.New(),
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Heartbeat: time.Hour, Tokens: tokens}
	f.srv = httptest.NewServer(s.Handler())
	t.Cleanup(f.srv.Close)
	return f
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
		{"GET", "/stream?after=-1", "", "invalid_after"},
		{"GET", "/nope", "", "route_not_found"},
	}
	for _, c := range cases {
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
	f := setup(t, []Token{{Name: "copilot", SHA256: hash("r-token"), Scope: ScopeRead},
		{Name: "console", SHA256: hash("a-token"), Scope: ScopeAck}})
	ack := "/incidents/" + f.ids[0] + "/ack"
	cases := []struct {
		method, path, token string
		want                int
	}{
		{"GET", "/incidents", "", 401},
		{"GET", "/incidents", "wrong", 401},
		{"GET", "/incidents", "r-token", 200},
		{"POST", ack, "r-token", 403}, // an agent can read but not acknowledge
		{"POST", ack, "a-token", 201},
		{"GET", "/healthz", "", 200},
		{"GET", "/readyz", "", 200},
		{"GET", "/openapi.json", "", 200},
	}
	for _, c := range cases {
		resp, b := f.do(t, c.method, c.path, c.token, `{"operator":"dana"}`)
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
	if _, _, err := f.store.Acknowledge(ctx, f.ids[0], "dana", "", ""); err != nil {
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
	routes := []string{"GET /incidents", "GET /incidents/{id}", "POST /incidents/{id}/ack", "GET /stream",
		"GET /healthz", "GET /readyz", "GET /openapi.json", "GET /metrics"}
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
