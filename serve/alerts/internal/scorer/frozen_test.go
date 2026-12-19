package scorer

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const fixtureDir = "../../../../contracts/fixtures/pca_scorer/21.03/"

func fileSHA(t testing.TB, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

func TestLoadFrozenMatchesPhase3ParamsHash(t *testing.T) {
	p := fixtureDir + "frozen_params.json"
	f, err := LoadFrozen(p, fileSHA(t, p))
	if err != nil {
		t.Fatal(err)
	}
	// The value Phase 3 printed in evals/results/hai-21.03-validation.md (PR 6), from Python.
	if want := "45030e1a923a5d38da49de428e75ae9a008de696b4e71d3a6be3c56521677d53"; f.ParamsSHA256 != want {
		t.Fatalf("params sha256 %s, want %s", f.ParamsSHA256, want)
	}
	if f.Champion != "pca" || f.K != 0.7937005259840997 || f.DatasetVersion != "21.03" {
		t.Fatalf("champion %+v", f)
	}
}

func TestPyFloatRepr(t *testing.T) {
	cases := map[float64]string{
		4.0: "4.0", 0.1: "0.1", 1e-05: "1e-05", 1.5e16: "1.5e+16", 1e16: "1e+16",
		123456789012345.6: "123456789012345.6", 0.7937005259840997: "0.7937005259840997", 1e-4: "0.0001",
		5e-324: "5e-324", 1.7976931348623157e308: "1.7976931348623157e+308", 100.0: "100.0", 2.5e-7: "2.5e-07",
	}
	for f, want := range cases { // expected values printed by CPython's repr()
		if got := pyFloatRepr(f); got != want {
			t.Errorf("%v: got %s want %s", f, got, want)
		}
	}
}

func TestPyStringEscapes(t *testing.T) {
	var b strings.Builder
	pyString(&b, "a\"b\\c\n\té😀")
	if want := `"a\"b\\c\n\t\u00e9\ud83d\ude00"`; b.String() != want { // json.dumps, ensure_ascii=True
		t.Fatalf("got %s want %s", b.String(), want)
	}
}

func TestLoadFrozenRefuses(t *testing.T) {
	p := fixtureDir + "frozen_params.json"
	if _, err := LoadFrozen(p, strings.Repeat("0", 64)); !errors.Is(err, ErrHashMismatch) {
		t.Fatalf("wrong pin accepted: %v", err)
	}
	if _, err := LoadFrozen(p, ""); !errors.Is(err, ErrHashMismatch) {
		t.Fatalf("empty pin accepted: %v", err)
	}
	b, _ := os.ReadFile(p)
	cascade := strings.Replace(string(b), `"champion": "pca"`, `"champion": "cascade"`, 1)
	q := filepath.Join(t.TempDir(), "f.json")
	_ = os.WriteFile(q, []byte(cascade), 0o600)
	if _, err := LoadFrozen(q, fileSHA(t, q)); !errors.Is(err, ErrUnsupportedRule) {
		t.Fatalf("cascade champion accepted: %v", err)
	}
}

func TestLoadArtifactRefuses(t *testing.T) {
	p := fixtureDir + "pca_scorer.json"
	b, _ := os.ReadFile(p)
	for name, edit := range map[string][2]string{
		"schema":   {`"schema_version": "pca_scorer.v1"`, `"schema_version": "pca_scorer.v2"`},
		"contract": {`"contract_version": "1.0.0"`, `"contract_version": "2.0.0"`},
		"detector": {`"detector": "pca"`, `"detector": "cnn"`},
		"smooth":   {`"smooth_seconds": 10`, `"smooth_seconds": 0`},
		"unknown":  {`"detector": "pca"`, `"detector": "pca", "surprise": 1`},
	} {
		s := strings.Replace(string(b), edit[0], edit[1], 1)
		if s == string(b) {
			t.Fatalf("%s: edit did not apply", name)
		}
		q := filepath.Join(t.TempDir(), name+".json")
		_ = os.WriteFile(q, []byte(s), 0o600)
		if _, err := LoadArtifact(q, fileSHA(t, q)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
