package security

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"testing"
	"unicode/utf8"
)

// This opt-in exporter runs the production deterministic profiles, not a
// Python approximation. Only offsets/hashes are emitted, never source values.
func TestPIISpanAcceptanceExport(t *testing.T) {
	path := os.Getenv("PII_SPAN_ACCEPTANCE_INPUT")
	if path == "" {
		t.Skip("opt-in external span evaluation")
	}
	t.Setenv("SECURITY_ENCRYPTION_SECRET", "isolated-span-acceptance-secret-20261031")
	service, err := NewSecurityService("../../config/security_policy.yaml", t.TempDir()+"/audit.log")
	if err != nil {
		t.Fatal(err)
	}
	defer service.Close()
	f, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 65536), 2*1024*1024)
	for scanner.Scan() {
		var item struct {
			ID      string `json:"id"`
			Content string `json:"content"`
		}
		if err := json.Unmarshal(scanner.Bytes(), &item); err != nil {
			t.Fatal(err)
		}
		for _, profile := range []string{"regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"} {
			result, err := service.EvaluateSecurityProfile(context.Background(), profile, item.Content)
			if err != nil {
				t.Fatal(err)
			}
			spans := make([]map[string]interface{}, 0, len(result.FinalSpans))
			for _, span := range result.FinalSpans {
				start, end, mapped := span.Start, span.End, true
				if span.CoordinateSpace != "original" && result.ASDF.NormalizedText != item.Content {
					norm := result.ASDF.NormalizedText
					mapped = start >= 0 && end > start && end <= len(norm)
					if mapped {
						value := norm[start:end]
						mapped = strings.Count(item.Content, value) == 1
						if mapped {
							start = strings.Index(item.Content, value)
							end = start + len(value)
						}
					}
				}
				mapped = mapped && start >= 0 && end > start && end <= len(item.Content)
				if mapped {
					start, end = utf8.RuneCountInString(item.Content[:start]), utf8.RuneCountInString(item.Content[:end])
				} else {
					start, end = -1, -1
				}
				spans = append(spans, map[string]interface{}{"type": span.SensitiveType, "start": start, "end": end, "mapped": mapped, "coordinate_space": span.CoordinateSpace})
			}
			raw, err := json.Marshal(map[string]interface{}{"id": item.ID, "profile": profile, "spans": spans, "decision": result.Decision, "latency_ms": result.LatencyMS, "content_sha256": asdfTextHash(item.Content), "pipeline_version": result.PipelineVersion})
			if err != nil {
				t.Fatal(err)
			}
			fmt.Printf("PII_SPAN_RESULT:%s\n", raw)
		}
	}
	if err := scanner.Err(); err != nil {
		t.Fatal(err)
	}
}
