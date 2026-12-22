package config

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func write(t *testing.T, body string) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "c.json")
	if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
	return p
}

const valid = `{"dataset_version":"21.03","artifact":{"path":"a","sha256":"x"},"frozen":{"path":"f","sha256":"y"},
"store_path":"s.db","plants":[{"id":"p1","source":{"kind":"synth"}}],
"routes":[{"name":"pager","url":"http://x","severities":["high"],"timeout":"3s"}]}`

func TestLoadDefaultsAndExample(t *testing.T) {
	c, err := Load(write(t, valid))
	if err != nil {
		t.Fatal(err)
	}
	if c.Overflow != "block" || c.Engine.OpenAfterS != 5 || time.Duration(c.Routes[0].Timeout) != 3*time.Second {
		t.Fatalf("defaults: %+v", c)
	}
	if c.HistoryS != 4*3600 {
		t.Fatalf("history_s default %d", c.HistoryS)
	}
	longest := strings.Replace(valid, `"store_path"`, `"history_s":172800,"store_path"`, 1)
	if _, err := Load(write(t, longest)); err != nil {
		t.Fatalf("the longest history allowed: %v", err)
	}
	if p := c.Engine.Params(2); p.Line != 2 || p.ClearAfterS != 120 {
		t.Fatalf("params %+v", p)
	}
	c.Engine.Parity = true
	if p := c.Engine.Params(2); p.ClearAfterS != 1 || p.OpenAfterS != 1 {
		t.Fatalf("parity params %+v", p)
	}
	if _, err := Load("../../configs/fixture.json"); err != nil {
		t.Fatalf("committed example config: %v", err)
	}
}

const hash64 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

// TestAuthAndPlantChampion: a public address with hashed tokens, and a plant calibrated on its own champion.
func TestAuthAndPlantChampion(t *testing.T) {
	body := strings.Replace(valid, `"store_path"`, `"http_addr":"0.0.0.0:8080","auth":{"tokens":[{"name":"agent","sha256":"`+
		hash64+`","scope":"read"}]},"store_path"`, 1)
	body = strings.Replace(body, `"source":{"kind":"synth"}`, `"source":{"kind":"synth"},"champion":{"dataset_version":"23.05",`+
		`"artifact":{"path":"a2","sha256":"x2"},"frozen":{"path":"f2","sha256":"y2"}}`, 1)
	c, err := Load(write(t, body))
	if err != nil {
		t.Fatal(err)
	}
	if got := c.ChampionFor(c.Plants[0]); got.DatasetVersion != "23.05" || got.Frozen.Path != "f2" {
		t.Fatalf("plant champion %+v", got)
	}
	if got := c.ChampionFor(Plant{}); got.DatasetVersion != "21.03" || got.Artifact.Path != "a" {
		t.Fatalf("global champion %+v", got)
	}
}

// TestTokenHashFromEnv: compose keeps the token hash out of the public repo and passes it in the environment.
func TestTokenHashFromEnv(t *testing.T) {
	body := strings.Replace(valid, `"store_path"`, `"http_addr":"0.0.0.0:8080","auth":{"tokens":[{"name":"local",`+
		`"sha256_env":"ALERTS_TEST_TOKEN_SHA256","scope":"ack"}]},"store_path"`, 1)
	t.Setenv("ALERTS_TEST_TOKEN_SHA256", hash64)
	c, err := Load(write(t, body))
	if err != nil {
		t.Fatal(err)
	}
	if c.Auth.Tokens[0].SHA256 != hash64 {
		t.Fatalf("token hash from env: %+v", c.Auth.Tokens[0])
	}
	t.Setenv("ALERTS_TEST_TOKEN_SHA256", "")
	if _, err := Load(write(t, body)); err == nil || !strings.Contains(err.Error(), "ALERTS_TEST_TOKEN_SHA256 is not set") {
		t.Fatalf("unset env must be refused, got %v", err)
	}
	both := strings.Replace(body, `"sha256_env"`, `"sha256":"`+hash64+`","sha256_env"`, 1)
	if _, err := Load(write(t, both)); err == nil || !strings.Contains(err.Error(), "not both") {
		t.Fatalf("sha256 and sha256_env together must be refused, got %v", err)
	}
	t.Setenv("ALERTS_TOKEN_SHA256", "")
	if _, err := Load("../../configs/compose.json"); err == nil {
		t.Fatal("compose config must refuse to start without its token hash")
	}
	t.Setenv("ALERTS_TOKEN_SHA256", hash64)
	if _, err := Load("../../configs/compose.json"); err != nil {
		t.Fatalf("committed compose config: %v", err)
	}
}

func TestLoadRefuses(t *testing.T) {
	token := `{"name":"a","sha256":"` + hash64 + `","scope":"read"}`
	cases := map[string]string{
		"unknown field":    strings.Replace(valid, `"store_path"`, `"surprise":1,"store_path"`, 1),
		"no pin":           strings.Replace(valid, `"sha256":"x"`, `"sha256":""`, 1),
		"bad overflow":     strings.Replace(valid, `"store_path"`, `"overflow":"drop","store_path"`, 1),
		"bad source":       strings.Replace(valid, `"kind":"synth"`, `"kind":"opcua"`, 1),
		"parquet no split": strings.Replace(valid, `"kind":"synth"`, `"kind":"parquet"`, 1),
		"bad duration":     strings.Replace(valid, `"3s"`, `"soon"`, 1),
		"route no timeout": strings.Replace(valid, `,"timeout":"3s"`, ``, 1),
		"duplicate plant":  strings.Replace(valid, `[{"id":"p1","source":{"kind":"synth"}}]`, `[{"id":"p1","source":{"kind":"synth"}},{"id":"p1","source":{"kind":"synth"}}]`, 1),
		"public no tokens": strings.Replace(valid, `"store_path"`, `"http_addr":"0.0.0.0:8080","store_path"`, 1),
		"token not hashed": strings.Replace(valid, `"store_path"`, `"auth":{"tokens":[{"name":"a","sha256":"secret","scope":"read"}]},"store_path"`, 1),
		"token bad scope":  strings.Replace(valid, `"store_path"`, `"auth":{"tokens":[{"name":"a","sha256":"`+hash64+`","scope":"admin"}]},"store_path"`, 1),
		"retry inverted":   strings.Replace(valid, `"store_path"`, `"retry_base":"2s","retry_max":"1s","store_path"`, 1),
		"route ack kind":   strings.Replace(valid, `"timeout":"3s"`, `"timeout":"3s","kinds":["acknowledged"]`, 1),
		"history too long": strings.Replace(valid, `"store_path"`, `"history_s":172801,"store_path"`, 1),
		"bad time zone":    strings.Replace(valid, `{"id":"p1",`, `{"id":"p1","time_zone":"Asia/Atlantis",`, 1),
		"no top tags":      strings.Replace(valid, `"store_path"`, `"engine":{"top_tags":0},"store_path"`, 1),
		"too many tags":    strings.Replace(valid, `"store_path"`, `"engine":{"top_tags":21},"store_path"`, 1),
		"bad engine":       strings.Replace(valid, `"store_path"`, `"engine":{"clear_ratio":1.5},"store_path"`, 1),
		"duplicate route":  strings.Replace(valid, `"routes":[`, `"routes":[{"name":"pager","url":"http://y","severities":["low"],"timeout":"3s"},`, 1),
		"duplicate token":  strings.Replace(valid, `"store_path"`, `"auth":{"tokens":[`+token+`,`+token+`]},"store_path"`, 1),
		"short token hash": strings.Replace(valid, `"store_path"`, `"auth":{"tokens":[{"name":"a","sha256":"e3b0c442","scope":"read"}]},"store_path"`, 1),
		"maintenance ends before it starts": strings.Replace(valid, `{"id":"p1",`, `{"id":"p1","maintenance":[`+
			`{"start":"2020-07-08T02:00:00Z","end":"2020-07-08T01:00:00Z","reason":"x"}],`, 1),
		"route bad sev":  strings.Replace(valid, `["high"]`, `["critical"]`, 1),
		"shed no budget": strings.Replace(valid, `"store_path"`, `"overflow":"shed","shed_after":"0s","store_path"`, 1),
		"plant champion unpinned": strings.Replace(valid, `"source":{"kind":"synth"}`,
			`"source":{"kind":"synth"},"champion":{"dataset_version":"23.05","artifact":{"path":"a2","sha256":""},"frozen":{"path":"f2","sha256":"z"}}`, 1),
	}
	for name, body := range cases {
		if _, err := Load(write(t, body)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
