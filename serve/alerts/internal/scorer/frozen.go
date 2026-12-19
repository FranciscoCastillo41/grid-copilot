package scorer

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
	"unicode/utf16"
)

// ErrUnsupportedRule means the frozen champion needs a detector this service does not serve (e.g. the CNN).
var ErrUnsupportedRule = errors.New("frozen champion rule is not servable here")

// Frozen is the champion read from Phase 3's frozen params file (ADR 0009, evals/frozen/*.json).
type Frozen struct {
	SourceRunID    string
	GitSHA         string
	DatasetVersion string
	Champion       string
	K              float64 // alarm line = K x artifact anchor
	// ParamsSHA256 is recomputed here exactly as Python's Frozen.params_sha256() does, so an incident can be
	// traced to the same hash the Phase 3 reports print.
	ParamsSHA256 string
	FileSHA256   string
}

type frozenFile struct {
	SourceRunID    string                     `json:"source_run_id"`
	GitSHA         string                     `json:"git_sha"`
	DatasetVersion string                     `json:"dataset_version"`
	Champion       string                     `json:"champion"`
	Choices        map[string]json.RawMessage `json:"choices"`
}

type rule struct {
	Kind     string  `json:"kind"`
	Detector string  `json:"detector"`
	K        float64 `json:"k"`
}

// LoadFrozen reads and pins the frozen params file and extracts the champion's rule.
func LoadFrozen(path, wantSHA256 string) (*Frozen, error) {
	b, sum, err := readPinned(path, wantSHA256)
	if err != nil {
		return nil, err
	}
	var f frozenFile
	if err := json.Unmarshal(b, &f); err != nil {
		return nil, fmt.Errorf("decoding %s: %w", path, err)
	}
	raw, ok := f.Choices[f.Champion]
	if !ok {
		return nil, fmt.Errorf("%s: champion %q has no entry in choices", path, f.Champion)
	}
	var c struct {
		Rule rule `json:"rule"`
	}
	if err := json.Unmarshal(raw, &c); err != nil {
		return nil, fmt.Errorf("decoding champion rule: %w", err)
	}
	if c.Rule.Kind != "single" || c.Rule.Detector != "pca" {
		return nil, fmt.Errorf("champion %q rule kind=%q detector=%q: %w", f.Champion, c.Rule.Kind, c.Rule.Detector,
			ErrUnsupportedRule)
	}
	if !(c.Rule.K > 0) || math.IsInf(c.Rule.K, 0) {
		return nil, fmt.Errorf("champion k %v must be positive and finite", c.Rule.K)
	}
	params, err := paramsSHA256(b)
	if err != nil {
		return nil, err
	}
	return &Frozen{
		SourceRunID: f.SourceRunID, GitSHA: f.GitSHA, DatasetVersion: f.DatasetVersion, Champion: f.Champion,
		K: c.Rule.K, ParamsSHA256: params, FileSHA256: sum,
	}, nil
}

// paramsSHA256 reproduces evals' `sha256(json.dumps({k: v.model_dump(mode="json") ...}, sort_keys=True))` over
// the file's "choices" object: sorted keys, ", " and ": " separators, ASCII-escaped strings, Python float repr.
func paramsSHA256(file []byte) (string, error) {
	dec := json.NewDecoder(bytes.NewReader(file))
	dec.UseNumber()
	var top map[string]any
	if err := dec.Decode(&top); err != nil {
		return "", fmt.Errorf("decoding frozen params: %w", err)
	}
	choices, ok := top["choices"]
	if !ok {
		return "", errors.New("frozen params: no choices")
	}
	var buf strings.Builder
	if err := pyDump(&buf, choices); err != nil {
		return "", err
	}
	sum := sha256.Sum256([]byte(buf.String()))
	return hex.EncodeToString(sum[:]), nil
}

func pyDump(w *strings.Builder, v any) error {
	switch x := v.(type) {
	case nil:
		w.WriteString("null")
	case bool:
		w.WriteString(map[bool]string{true: "true", false: "false"}[x])
	case string:
		pyString(w, x)
	case json.Number:
		s := string(x)
		if !strings.ContainsAny(s, ".eE") { // a Python int
			w.WriteString(s)
			return nil
		}
		f, err := strconv.ParseFloat(s, 64)
		if err != nil {
			return fmt.Errorf("number %q: %w", s, err)
		}
		w.WriteString(pyFloatRepr(f))
	case []any:
		w.WriteByte('[')
		for i, e := range x {
			if i > 0 {
				w.WriteString(", ")
			}
			if err := pyDump(w, e); err != nil {
				return err
			}
		}
		w.WriteByte(']')
	case map[string]any:
		keys := make([]string, 0, len(x))
		for k := range x {
			keys = append(keys, k)
		}
		sort.Strings(keys) // Python sorts str keys by code point; Go compares bytes: same order for UTF-8.
		w.WriteByte('{')
		for i, k := range keys {
			if i > 0 {
				w.WriteString(", ")
			}
			pyString(w, k)
			w.WriteString(": ")
			if err := pyDump(w, x[k]); err != nil {
				return err
			}
		}
		w.WriteByte('}')
	default:
		return fmt.Errorf("unexpected JSON value %T", v)
	}
	return nil
}

func pyString(w *strings.Builder, s string) {
	w.WriteByte('"')
	for _, r := range s {
		switch {
		case r == '"':
			w.WriteString(`\"`)
		case r == '\\':
			w.WriteString(`\\`)
		case r == '\n':
			w.WriteString(`\n`)
		case r == '\r':
			w.WriteString(`\r`)
		case r == '\t':
			w.WriteString(`\t`)
		case r == '\b':
			w.WriteString(`\b`)
		case r == '\f':
			w.WriteString(`\f`)
		case r < 0x20 || r > 0x7e:
			if r > 0xffff {
				hi, lo := utf16.EncodeRune(r)
				fmt.Fprintf(w, `\u%04x\u%04x`, hi, lo)
			} else {
				fmt.Fprintf(w, `\u%04x`, r)
			}
		default:
			w.WriteRune(r)
		}
	}
	w.WriteByte('"')
}

// pyFloatRepr formats like Python's float.__repr__: shortest round-trip digits, scientific notation when the
// exponent is < -4 or >= 16 ("1e-05", "1.5e+16"), otherwise positional with at least one decimal ("4.0").
func pyFloatRepr(f float64) string {
	switch {
	case math.IsNaN(f):
		return "NaN"
	case math.IsInf(f, 1):
		return "Infinity"
	case math.IsInf(f, -1):
		return "-Infinity"
	}
	e := strconv.FormatFloat(f, 'e', -1, 64) // e.g. "-1.2345e-05"
	mant, expS, _ := strings.Cut(e, "e")
	exp, _ := strconv.Atoi(expS)
	if exp < -4 || exp >= 16 {
		sign := "+"
		if exp < 0 {
			sign, exp = "-", -exp
		}
		return fmt.Sprintf("%se%s%02d", mant, sign, exp)
	}
	s := strconv.FormatFloat(f, 'f', -1, 64)
	if !strings.Contains(s, ".") {
		s += ".0"
	}
	return s
}
